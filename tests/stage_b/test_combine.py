"""Combine, investigator cuts and the final check, on fixture episodes built in-process."""

from __future__ import annotations

import hashlib
import importlib.util
from datetime import date
from pathlib import Path

import pytest

from redflag_sim.stage_b.accept import ApprovedDetector
from redflag_sim.stage_b.background import build_background
from redflag_sim.stage_b.combine import (
    BACKGROUND,
    CUT_SAMPLE,
    CombineError,
    Expected,
    Source,
    background_sample,
    check_dataset,
    combine,
    cut,
    final_check,
    read_tables,
)
from redflag_sim.world import World
from redflag_sim.world.core import WorldInvariantError
from redflag_sim.world.export import export
from redflag_sim.world.institution import Profile

from .conftest import FIXTURES, REPO

BRANCH_SEED = 2222
START, END = date(2024, 7, 1), date(2025, 6, 30)


def _fixture_world(name: str, out: Path) -> Path:
    spec = importlib.util.spec_from_file_location(f"fixture_{name}", FIXTURES / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    export(module.build(), out)
    return out


def _background(out: Path, size: int = 12, seed: int = 99, branch_seed: int = BRANCH_SEED) -> Path:
    return build_background(out, seed=seed, size=size, start=START, end=END, institution=Profile.default(),
                            branch_seed=branch_seed)


def _expected(combined, episode_id: str) -> Expected:
    labels: dict[str, list[str]] = {}
    for ep, txn, tag in combined.evidence:
        if ep == episode_id:
            labels.setdefault(tag, []).append(txn)
    return Expected(episode_id, {f: tuple(sorted(t)) for f, t in labels.items()})


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    root = tmp_path_factory.mktemp("worlds")
    return {
        "episode_001": _fixture_world("structuring_episode", root / "structuring"),
        "episode_002": _fixture_world("two_flag_episode", root / "two_flag"),
        BACKGROUND: _background(root / "background"),
    }


@pytest.fixture(scope="module")
def approved(structuring_card, funnel_card):
    return [ApprovedDetector.from_files(c, REPO / "cards" / c.id / "detector.sql")
            for c in (structuring_card, funnel_card)]


def _sources(worlds) -> list[Source]:
    return [Source(name, path) for name, path in worlds.items()]


def _digest(observable: Path) -> str:
    return hashlib.sha256(b"".join(p.read_bytes() for p in sorted(observable.glob("*.csv")))).hexdigest()


def test_combining_two_episodes_and_background_gives_one_consistent_dataset(tmp_path, worlds):
    combined = combine(_sources(worlds), tmp_path, tags=["rf_cash_structuring", "rf_funnel_account"])
    tables = read_tables(combined.observable_dir)
    for table, key in (("customers", "customer_id"), ("accounts", "account_id"), ("transactions", "txn_id")):
        ids = [r[key] for r in tables[table]]
        assert len(ids) == len(set(ids))
        assert len(ids) == sum(len(read_tables(w / "observable")[table]) for w in worlds.values())
    customers = {c["customer_id"] for c in tables["customers"]}
    accounts = {a["account_id"] for a in tables["accounts"]}
    branches = {b["branch_id"] for b in tables["branches"]}
    assert all(a["customer_id"] in customers and a["branch_id"] in branches for a in tables["accounts"])
    assert all(t["account_id"] in accounts for t in tables["transactions"])
    assert all(t["branch_id"] in branches for t in tables["transactions"] if t["branch_id"])
    assert tables["branches"] == read_tables(worlds[BACKGROUND] / "observable")["branches"]
    assert {s for s in combined.owner.values()} == set(worlds)
    assert {ep for ep, _, _ in combined.evidence} == {"episode_001", "episode_002"}
    assert sorted(combined.customers_of(BACKGROUND)) == sorted(
        c["customer_id"] for c in read_tables(worlds[BACKGROUND] / "observable")["customers"])


def test_combining_is_byte_identical_across_runs(tmp_path, worlds):
    first = combine(_sources(worlds), tmp_path / "a")
    second = combine(_sources(worlds), tmp_path / "b")
    assert _digest(first.observable_dir) == _digest(second.observable_dir)


def test_an_id_collision_fails_loudly(tmp_path, worlds):
    with pytest.raises(CombineError, match="ID collision: customer_id"):
        combine([Source("episode_001", worlds["episode_001"]), Source("episode_009", worlds["episode_001"])],
                tmp_path)


def test_a_different_branch_table_is_refused(tmp_path, worlds):
    other = _background(tmp_path / "other", branch_seed=7)
    with pytest.raises(CombineError, match="different branch table"):
        combine([Source("episode_001", worlds["episode_001"]), Source(BACKGROUND, other)], tmp_path / "out")


def test_a_flag_name_in_a_memo_is_refused(tmp_path, worlds):
    world = World(seed=5, branch_seed=BRANCH_SEED, institution=Profile.default())
    customer = world.add_customer(occupation="chef", onboarded="2024-01-02")
    account = world.open_account(customer, opened="2024-01-03", opening_balance=1000)
    world.post(account, "debit", "CARD_PURCHASE", 12, "2024-02-05 12:31:00", memo="re rf_cash_structuring")
    export(world, tmp_path / "leaky")
    with pytest.raises(CombineError, match="leak"):
        combine([Source("episode_001", worlds["episode_001"]), Source("episode_002", tmp_path / "leaky")],
                tmp_path / "out", tags=["rf_cash_structuring"])


def _memo_world(out: Path, memo: str, *, profiled: bool = False) -> Path:
    """A one-customer world whose card purchase carries ``memo``; ``profiled`` gives it a true profile."""
    world = World(seed=5, branch_seed=BRANCH_SEED, institution=Profile.default())
    if profiled:
        from redflag_sim.segments.builtin import BUILTIN
        from redflag_sim.segments.truth import draw_true_profile

        true = draw_true_profile(world, BUILTIN["retail_salaried"], "probe/profile/0")
        customer = world.add_profiled_customer(true, history_start="2024-07-01", end="2024-09-30")
        account = world.accounts_of(customer)[0]
    else:
        customer = world.add_customer(occupation="chef", onboarded="2024-01-02")
        account = world.open_account(customer, opened="2024-01-03", opening_balance=1000)
    world.post(account, "debit", "CARD_PURCHASE", 12, "2024-08-05 12:31:00", memo=memo)
    export(world, out)
    return out


@pytest.mark.parametrize("memo", ["re Cash Structuring", "CASH STRUCTURING", "funnel account top-up"])
def test_a_plain_flag_name_in_a_memo_is_refused(tmp_path, worlds, memo):
    leaky = _memo_world(tmp_path / "leaky", memo)
    with pytest.raises(CombineError, match="leak"):
        combine([Source("episode_001", worlds["episode_001"]), Source("episode_002", leaky)],
                tmp_path / "out", tags=["rf_cash_structuring", "rf_funnel_account"])


def test_a_pinned_profile_id_in_a_memo_is_refused(tmp_path, worlds):
    import json

    probe = _memo_world(tmp_path / "probe", "lunch", profiled=True)
    (profile_id,) = [p["profile_id"] for p in
                     json.loads((probe / "answer" / "true_profiles.json").read_text()).values()]
    # The world's own export refuses it (the in-sandbox guard) ...
    with pytest.raises(WorldInvariantError, match="leak"):
        _memo_world(tmp_path / "inside", f"ref {profile_id.lower()}", profiled=True)
    # ... and so does combine, for a script that wrote its tables some other way.
    transactions = probe / "observable" / "transactions.csv"
    assert ",lunch" in transactions.read_text()
    transactions.write_text(transactions.read_text().replace(",lunch", f",ref {profile_id}"))
    with pytest.raises(CombineError, match="leak"):
        combine([Source("episode_001", worlds["episode_001"]), Source("episode_002", probe)],
                tmp_path / "out", tags=["rf_cash_structuring"])


def test_ordinary_vocabulary_does_not_trip_the_leak_guard(tmp_path, worlds):
    from redflag_sim.segments.vocabulary import INDUSTRIES, OCCUPATIONS
    from redflag_sim.world.rules import MERCHANTS

    memo = "; ".join((*INDUSTRIES, *OCCUPATIONS, *MERCHANTS, "cash", "structuring costs", "account", "PAYROLL"))
    fine = _memo_world(tmp_path / "fine", memo, profiled=True)
    combined = combine([Source("episode_001", worlds["episode_001"]), Source("episode_002", fine)],
                       tmp_path / "out", tags=["rf_cash_structuring", "rf_funnel_account"])
    assert combined.owner


def test_a_plain_name_that_is_ordinary_vocabulary_is_reported_not_guarded():
    from redflag_sim.world.export import leak_phrases

    phrases, collisions = leak_phrases(["rf_cash_structuring", "rf_florists", "rf_retail_clerk", "evidence"])
    assert phrases == {"cash structuring"}
    assert collisions == {"rf_florists": "florists", "rf_retail_clerk": "retail clerk"}


def test_background_sample_is_deterministic_and_sized():
    pool = [f"c{i:02d}" for i in range(30)]
    sample = background_sample(pool, seed=11)
    assert CUT_SAMPLE[0] <= len(sample) <= CUT_SAMPLE[1]
    assert sample == background_sample(list(reversed(pool)), seed=11)
    assert set(sample) <= set(pool)
    assert background_sample(pool[:3], seed=11) == sorted(pool[:3])
    sizes = {len(background_sample(pool, seed=s)) for s in range(40)}
    assert min(sizes) >= CUT_SAMPLE[0] and max(sizes) <= CUT_SAMPLE[1] and len(sizes) > 1


def test_a_cut_holds_its_episode_plus_the_sample(tmp_path, worlds):
    combined = combine(_sources(worlds), tmp_path)
    sample = background_sample(combined.customers_of(BACKGROUND), seed=3)
    keep = combined.customers_of("episode_001") + sample
    tables = read_tables(cut(combined, keep, tmp_path / "cut"))
    assert sorted(c["customer_id"] for c in tables["customers"]) == sorted(keep)
    accounts = {a["account_id"] for a in tables["accounts"]}
    assert all(combined.account_customer[a] in keep for a in accounts)
    assert {t["account_id"] for t in tables["transactions"]} <= accounts
    assert len(tables["branches"]) == len(read_tables(combined.observable_dir)["branches"])


def test_the_final_check_passes_on_clean_episodes(tmp_path, worlds, approved):
    combined = combine(_sources(worlds), tmp_path)
    expected = [_expected(combined, "episode_001"), _expected(combined, "episode_002")]
    assert set(expected[1].labels) == {"rf_cash_structuring", "rf_funnel_account"}
    cuts = {ep: cut(combined, combined.customers_of(ep) + background_sample(combined.customers_of(BACKGROUND), i),
                    tmp_path / ep) for i, ep in enumerate(("episode_001", "episode_002"))}
    results = final_check(combined, cuts, approved, expected, tmp_path / "check")
    assert [r.where for r in results] == ["combined data", "investigator cut episode_001",
                                          "investigator cut episode_002"]
    assert all(r.ok for r in results), [r.problems for r in results]
    assert results[0].hits["rf_cash_structuring"] >= 2


def test_a_label_without_its_detector_firing_is_a_lost_hit(tmp_path, worlds, approved):
    combined = combine(_sources(worlds), tmp_path)
    expected = [_expected(combined, "episode_001")]
    funnel_txns = expected[0].labels["rf_cash_structuring"]
    planted = [Expected("episode_001", {"rf_cash_structuring": funnel_txns, "rf_funnel_account": funnel_txns}),
               _expected(combined, "episode_002")]
    result = check_dataset(combined.observable_dir, "combined data", approved, planted, combined, tmp_path / "c")
    assert any("lost hit: rf_funnel_account" in p and "episode_001" in p for p in result.problems)


def test_an_unlabelled_hit_is_a_new_hit(tmp_path, worlds, approved):
    combined = combine(_sources(worlds), tmp_path)
    expected = [_expected(combined, "episode_001")]  # episode_002's labels left out
    result = check_dataset(combined.observable_dir, "combined data", approved, expected, combined, tmp_path / "c")
    assert any("new hit" in p and "episode_002" in p for p in result.problems)
    masked = [expected[0], Expected("episode_002", {}, masked=("rf_cash_structuring", "rf_funnel_account"))]
    result = check_dataset(combined.observable_dir, "combined data", approved, masked, combined, tmp_path / "m")
    assert result.ok, result.problems


COUNTERPARTY_SQL = """
SELECT list(DISTINCT CAST(a.customer_id AS VARCHAR)) AS customer_ids,
       list(DISTINCT CAST(t.account_id AS VARCHAR)) AS account_ids,
       list(CAST(t.txn_id AS VARCHAR) ORDER BY CAST(t.txn_id AS VARCHAR)) AS txn_ids,
       min(t.ts) AS window_start, max(t.ts) AS window_end,
       'Many wires to one counterparty.' AS explanation
FROM transactions AS t JOIN accounts AS a ON a.account_id = t.account_id
WHERE t.code = 'WIRE_OUT'
GROUP BY t.counterparty_name
HAVING count(*) >= 5
"""


def _wires(out: Path, seed: int, n: int) -> Path:
    world = World(seed=seed, branch_seed=BRANCH_SEED, institution=Profile.default())
    customer = world.add_customer(occupation="importer", onboarded="2024-01-02")
    account = world.open_account(customer, opened="2024-01-03", opening_balance=90_000)
    for i in range(n):
        world.post(account, "debit", "WIRE_OUT", 1000 + 37 * i, f"2024-03-{4 + 2 * i:02d} {10 + i}:{13 + 7 * i}:00",
                   counterparty_name="Harbor Freight Partners", counterparty_country="US", evidence="rf_wires")
    export(world, out)
    return out


def test_two_episodes_sharing_a_counterparty_are_reported_as_interference(tmp_path, structuring_card):
    detector = tmp_path / "wires.sql"
    detector.write_text(COUNTERPARTY_SQL)
    approved = [ApprovedDetector.from_files(structuring_card.__class__.from_dict(
        {**_card_dict(structuring_card), "id": "rf_wires"}), detector)]
    combined = combine([Source("episode_001", _wires(tmp_path / "a", 1, 3)),
                        Source("episode_002", _wires(tmp_path / "b", 2, 3))], tmp_path / "out")
    expected = [_expected(combined, "episode_001"), _expected(combined, "episode_002")]
    result = check_dataset(combined.observable_dir, "combined data", approved, expected, combined, tmp_path / "c")
    assert any("interference" in p and "episode_001, episode_002" in p for p in result.problems)
    assert any("lost hit" in p for p in result.problems)


def _card_dict(card):
    import yaml

    from redflag_sim.cards import dump_card_text

    return yaml.safe_load(dump_card_text(card))


CROWD_SQL = """
SELECT [CAST(a.customer_id AS VARCHAR)] AS customer_ids,
       list(DISTINCT CAST(t.account_id AS VARCHAR)) AS account_ids,
       list(CAST(t.txn_id AS VARCHAR) ORDER BY CAST(t.txn_id AS VARCHAR)) AS txn_ids,
       min(t.ts) AS window_start, max(t.ts) AS window_end,
       'Wires, in a bank with many customers.' AS explanation
FROM transactions AS t JOIN accounts AS a ON a.account_id = t.account_id
WHERE t.counterparty_name = 'Harbor Freight Partners' AND (SELECT count(*) FROM customers) >= 14
GROUP BY a.customer_id
"""


def test_a_label_that_stops_firing_in_its_cut_is_reported(tmp_path, structuring_card):
    detector = tmp_path / "crowd.sql"
    detector.write_text(CROWD_SQL)
    approved = [ApprovedDetector.from_files(structuring_card.__class__.from_dict(
        {**_card_dict(structuring_card), "id": "rf_wires"}), detector)]
    combined = combine([Source("episode_001", _wires(tmp_path / "a", 1, 3)),
                        Source(BACKGROUND, _background(tmp_path / "bg", size=15))], tmp_path / "out")
    expected = [_expected(combined, "episode_001")]
    sample = background_sample(combined.customers_of(BACKGROUND), seed=1)
    cuts = {"episode_001": cut(combined, combined.customers_of("episode_001") + sample, tmp_path / "cut")}
    results = final_check(combined, cuts, approved, expected, tmp_path / "check")
    assert results[0].ok, results[0].problems
    assert any("lost hit: rf_wires" in p and "investigator cut episode_001" in p for p in results[1].problems)
