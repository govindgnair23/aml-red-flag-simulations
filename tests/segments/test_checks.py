"""R96: approved detectors run over ordinary customers from each template, alone and mixed,
and each card's positive is replayed with the segment's ordinary activity around it."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from redflag_sim.cards import load_card
from redflag_sim.sandbox import sandbox_mode
from redflag_sim.sandbox.seatbelt import available as seatbelt_available
from redflag_sim.segments import activity, checks
from redflag_sim.segments.builtin import BUILTIN
from redflag_sim.segments.checks import Clash, check_key, check_segments
from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.segments.truth import draw_true_profile
from redflag_sim.stage_b.accept import ApprovedDetector
from redflag_sim.world import World
from redflag_sim.world.core import use_normal_override
from redflag_sim.world.institution import Profile
from redflag_sim.world.rules import DEFAULT_RETAIL_RULES

REPO = Path(__file__).resolve().parents[2]
STRUCTURING = REPO / "cards" / "rf_cash_structuring"
FIXTURES = REPO / "tests" / "fixtures" / "segments"
INSTITUTION = Profile.default()

seatbelt_only = pytest.mark.skipif(
    sandbox_mode() != "seatbelt" or not seatbelt_available(), reason="needs the macOS Seatbelt sandbox"
)

#: Every cash deposit over $1,000, one hit each.
BIG_CASH = """
SELECT [CAST(a.customer_id AS VARCHAR)] AS customer_ids, [CAST(t.account_id AS VARCHAR)] AS account_ids,
       [CAST(t.txn_id AS VARCHAR)] AS txn_ids, t.ts AS window_start, t.ts AS window_end,
       'a cash deposit over 1000' AS explanation
FROM transactions AS t JOIN accounts AS a ON a.account_id = t.account_id
WHERE t.code = 'CASH_DEPOSIT' AND t.amount > 1000
"""

#: Fires only when an individual and a business customer share the population: it pairs the
#: first individual's first transaction with the first business's.
CROSS_CUSTOMER = """
WITH firsts AS (
    SELECT c.type, min(c.customer_id) AS customer_id FROM customers AS c GROUP BY c.type
), txn AS (
    SELECT f.type, f.customer_id, min(t.account_id) AS account_id, min(t.txn_id) AS txn_id, min(t.ts) AS ts
    FROM firsts AS f JOIN accounts AS a ON a.customer_id = f.customer_id
    JOIN transactions AS t ON t.account_id = a.account_id
    GROUP BY f.type, f.customer_id
)
SELECT [CAST(i.customer_id AS VARCHAR), CAST(b.customer_id AS VARCHAR)] AS customer_ids,
       [CAST(i.account_id AS VARCHAR), CAST(b.account_id AS VARCHAR)] AS account_ids,
       [CAST(i.txn_id AS VARCHAR), CAST(b.txn_id AS VARCHAR)] AS txn_ids,
       least(i.ts, b.ts) AS window_start, greatest(i.ts, b.ts) AS window_end,
       'an individual and a business' AS explanation
FROM txn AS i JOIN txn AS b ON i.type = 'individual' AND b.type = 'business'
"""

#: The structuring deposits (>= $8,000) plus the customer's first smaller cash deposit.
OVERCITE = """
WITH big AS (
    SELECT a.customer_id, t.account_id, t.txn_id, t.ts FROM transactions AS t
    JOIN accounts AS a ON a.account_id = t.account_id
    WHERE t.code = 'CASH_DEPOSIT' AND t.amount >= 8000 AND t.amount < 10000
), small AS (
    SELECT a.customer_id, arg_min(t.txn_id, t.ts) AS txn_id FROM transactions AS t
    JOIN accounts AS a ON a.account_id = t.account_id
    WHERE t.code = 'CASH_DEPOSIT' AND t.amount < 8000
    GROUP BY a.customer_id
)
SELECT [CAST(b.customer_id AS VARCHAR)] AS customer_ids,
       list(DISTINCT CAST(b.account_id AS VARCHAR)) AS account_ids,
       list_append(list(CAST(b.txn_id AS VARCHAR) ORDER BY b.txn_id), CAST(any_value(s.txn_id) AS VARCHAR)) AS txn_ids,
       min(b.ts) AS window_start, max(b.ts) AS window_end, 'structuring and one more' AS explanation
FROM big AS b JOIN small AS s ON s.customer_id = b.customer_id
GROUP BY b.customer_id
HAVING count(*) >= 3
"""

SILENT = """
SELECT [CAST(customer_id AS VARCHAR)] AS customer_ids, [] AS account_ids, [] AS txn_ids,
       onboarded_date AS window_start, onboarded_date AS window_end, 'never' AS explanation
FROM customers WHERE false
"""

BROKEN = "SELECT * FROM no_such_table"


def _template(name: str) -> SegmentTemplate:
    return SegmentTemplate.from_dict(json.loads((FIXTURES / f"{name}.json").read_text()))


def _detector(tmp_path: Path, label: str, sql: str, positive: str | None = None) -> ApprovedDetector:
    """A copy of the structuring card with a planted detector (and optionally its own positive)."""
    card_dir = tmp_path / "cards" / label
    (card_dir / "examples").mkdir(parents=True)
    shutil.copy(STRUCTURING / "card.yaml", card_dir / "card.yaml")
    source = positive if positive is not None else (STRUCTURING / "examples" / "positive.py").read_text()
    (card_dir / "examples" / "positive.py").write_text(source)
    (card_dir / "detector.sql").write_text(sql)
    return ApprovedDetector.from_files(load_card(card_dir), card_dir / "detector.sql")


def _kinds(clashes: list[Clash]) -> set[tuple[str, tuple[str, ...]]]:
    return {(c.kind, c.segment_ids) for c in clashes}


# --------------------------------------------------------------------------- populations
@seatbelt_only
def test_a_detector_that_fires_on_ordinary_customers_is_a_clash(tmp_path):
    detector = _detector(tmp_path, "big_cash", BIG_CASH)
    clashes = check_segments([detector], [_template("restaurant")], INSTITUTION, tmp_path / "work")
    fired = [c for c in clashes if c.kind == "fires_on_ordinary"]
    assert len(fired) == 1
    clash = fired[0]
    assert clash.flag_id == "rf_cash_structuring"
    assert clash.segment_ids == ("restaurant",)
    assert clash.example.startswith("Ordinary customers in Small restaurants trigger the rf_cash_structuring")
    assert "cash deposit" in clash.example
    assert "$" in clash.example
    assert clash.example.endswith(".")


@seatbelt_only
def test_a_silent_detector_has_no_clash(tmp_path):
    detector = ApprovedDetector.from_files(load_card(STRUCTURING), STRUCTURING / "detector.sql")
    assert check_segments([detector], [BUILTIN["retail_salaried"]], INSTITUTION, tmp_path / "work") == []


@seatbelt_only
def test_mixed_populations_are_checked(tmp_path):
    detector = _detector(tmp_path, "cross", CROSS_CUSTOMER)
    templates = [BUILTIN["small_business"], BUILTIN["retail_salaried"]]
    clashes = check_segments([detector], templates, INSTITUTION, tmp_path / "work", seeds=(11,), size=6)
    fired = [c for c in clashes if c.kind == "fires_on_ordinary"]
    assert [c.segment_ids for c in fired] == [("retail_salaried", "small_business")]
    assert "Retail salaried and Small business" in fired[0].example


# --------------------------------------------------------------------------- positive replay
@seatbelt_only
def test_overciting_ordinary_rows_is_a_clash(tmp_path):
    detector = _detector(tmp_path, "overcite", OVERCITE)
    clashes = check_segments([detector], [_template("restaurant")], INSTITUTION, tmp_path / "work",
                             seeds=(11,), size=4)
    cited = [c for c in clashes if c.kind == "cites_ordinary"]
    assert [c.segment_ids for c in cited] == [("restaurant",)]
    assert "1 ordinary transaction" in cited[0].example
    assert "cash deposit" in cited[0].example


@seatbelt_only
def test_replay_failures_are_reported_not_skipped(tmp_path):
    retail = [BUILTIN["retail_salaried"]]
    fails = _detector(tmp_path, "fails", (STRUCTURING / "detector.sql").read_text(),
                      positive="def build():\n    raise RuntimeError('cannot build this world')\n")
    broken = _detector(tmp_path, "broken", BROKEN)
    silent = _detector(tmp_path, "silent", SILENT)

    def run(det, name):
        return check_segments([det], retail, INSTITUTION, tmp_path / name, seeds=(11,), size=4)

    failed = run(fails, "w1")
    assert _kinds(failed) == {("replay_failed", ("retail_salaried",))}
    assert "cannot build this world" in failed[0].example

    errors = run(broken, "w2")
    assert _kinds(errors) == {("detector_error", ("retail_salaried",))}
    assert all("error" in c.example for c in errors)
    # The same kind from both checks, told apart by phase: only the replay one is the card's alone.
    assert sorted(c.phase for c in errors) == ["population", "replay"]
    assert {c.phase for c in failed} == {"replay"}

    quiet = run(silent, "w3")
    assert _kinds(quiet) == {("positive_silent", ("retail_salaried",))}
    assert "silent" in quiet[0].example


@seatbelt_only
def test_a_card_without_a_positive_is_a_replay_failure(tmp_path):
    detector = _detector(tmp_path, "nopos", SILENT)
    (detector.detector.parent / "examples" / "positive.py").unlink()
    clashes = check_segments([detector], [BUILTIN["retail_salaried"]], INSTITUTION, tmp_path / "w",
                             seeds=(11,), size=2)
    assert _kinds(clashes) == {("replay_failed", ("retail_salaried",))}


@seatbelt_only
def test_no_resampling(tmp_path, monkeypatch):
    calls = []
    real = checks.run_detector

    def counting(*args, **kwargs):
        calls.append(args[0])
        return real(*args, **kwargs)

    monkeypatch.setattr(checks, "run_detector", counting)
    detector = _detector(tmp_path, "big_cash", BIG_CASH)
    templates = [_template("restaurant"), BUILTIN["retail_salaried"]]
    first = check_segments([detector], templates, INSTITUTION, tmp_path / "a", seeds=(11, 12), size=4)
    # Two templates alone plus mixed, two seeds each, plus one replay per template and seed: no retries.
    assert len(calls) == 3 * 2 + 2 * 2
    second = check_segments([detector], templates, INSTITUTION, tmp_path / "b", seeds=(11, 12), size=4)
    assert first == second
    assert any(c.kind == "fires_on_ordinary" for c in first)


@seatbelt_only
def test_failure_text_is_stable_across_work_dirs(tmp_path):
    """Stored examples must not carry work_dir, temp or sandbox paths (Task 6 keys results on them)."""
    script = "from pathlib import Path\ndef build():\n    raise RuntimeError(f'cannot build in {Path.cwd()}')\n"
    fails = _detector(tmp_path, "fails", SILENT, positive=script)
    retail = [BUILTIN["retail_salaried"]]
    first = check_segments([fails], retail, INSTITUTION, tmp_path / "one", seeds=(11,), size=2)
    second = check_segments([fails], retail, INSTITUTION, tmp_path / "two" / "deeper", seeds=(11,), size=2)
    assert first == second
    (clash,) = [c for c in first if c.kind == "replay_failed"]
    assert "cannot build in <work>/" in clash.example
    assert str(tmp_path) not in clash.example
    assert str(tmp_path.resolve()) not in clash.example


def test_failure_text_hides_temp_and_sandbox_paths(tmp_path):
    import tempfile

    tmp = Path(tempfile.gettempdir())
    text = (f"boom in {tmp / 'redflag-detect-ab12_x9' / 'sandbox' / 'work' / 'detector.sql'} "
            f"and {tmp.resolve() / 'redflag-settings-zz' / 'settings.json'} under {tmp_path / 'w'}")
    short = checks._short(text, tmp_path / "w")
    assert short == ("boom in <tmp>/<sandbox>/sandbox/work/detector.sql and <tmp>/<sandbox>/settings.json "
                     "under <work>")


@seatbelt_only
def test_a_build_without_evidence_is_a_replay_failure(tmp_path, monkeypatch):
    real = checks.run_build

    def no_evidence(*args, **kwargs):
        run = real(*args, **kwargs)
        (run.world_dir / "answer" / "evidence.csv").unlink()
        return run

    monkeypatch.setattr(checks, "run_build", no_evidence)
    detector = ApprovedDetector.from_files(load_card(STRUCTURING), STRUCTURING / "detector.sql")
    clashes = check_segments([detector], [BUILTIN["retail_salaried"]], INSTITUTION, tmp_path / "w",
                             seeds=(11,), size=2)
    assert _kinds(clashes) == {("replay_failed", ("retail_salaried",))}
    assert "evidence" in clashes[0].example


# --------------------------------------------------------------------------- replay contract
#: A hand-written script with a positive's shape (never a committed model-written example).
OVERRIDE_POSITIVE = FIXTURES / "override_positive.py"
#: SHA-256 of the committed structuring positive's customers, accounts, transactions and evidence
#: CSVs, built by ``run_build`` with no override at commit 91ce164 (before the override existed).
STRUCTURING_POSITIVE_SHA = "289e436356c3c705404d9a4c78fba7ed304301aecf6cb4d502a26ed1ba2c325d"


def _fixture_world(override) -> World:
    """The hand-written fixture's build, in-process, under ``override``."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("override_positive_fixture", OVERRIDE_POSITIVE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    use_normal_override(override)
    try:
        return module.build()
    finally:
        use_normal_override(None)


def test_the_override_replaces_the_planted_customers_ordinary_rules():
    template = _template("restaurant")
    profile = draw_true_profile(World(seed=11, institution=INSTITUTION), template, "replay/restaurant")
    world = _fixture_world(profile.to_dict())
    (model,) = world._normal_models
    assert model.rules == activity.rules_for(profile)
    assert world.normal_override == profile
    world.build()  # the intervention's replace="cash_deposits" still resolves


def test_without_an_override_the_fixture_keeps_its_own_rules():
    world = _fixture_world(None)
    assert world.normal_override is None
    assert world._normal_models[0].rules == tuple(DEFAULT_RETAIL_RULES)


@seatbelt_only
def test_without_an_override_the_committed_positive_builds_as_before(tmp_path):
    """The model-written positive runs only in the sandbox; its output matches the pre-override hash."""
    import hashlib

    from redflag_sim.stage_b.episode import run_build

    run = run_build(STRUCTURING / "examples" / "positive.py", tmp_path / "b", institution=INSTITUTION,
                    normal_override=None)
    assert run.ok, run.error
    digest = hashlib.sha256()
    for rel in ("observable/customers.csv", "observable/accounts.csv", "observable/transactions.csv",
                "answer/evidence.csv"):
        digest.update((run.world_dir / rel).read_bytes())
    assert digest.hexdigest() == STRUCTURING_POSITIVE_SHA


LINKED_POSITIVE = FIXTURES / "override_linked_positive.py"


def _linked_world(override) -> World:
    import importlib.util

    spec = importlib.util.spec_from_file_location("override_linked_fixture", LINKED_POSITIVE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    use_normal_override(override)
    try:
        return module.build()
    finally:
        use_normal_override(None)


def test_the_evidence_owner_is_found_from_a_build_without_the_override(tmp_path):
    from redflag_sim.world.export import export

    export(_linked_world(None), tmp_path / "baseline")
    assert checks.evidence_owner(tmp_path / "baseline") == 1  # created second, after a clean counterparty


def test_the_override_targets_the_evidence_owner_not_the_first_customer_given_a_normal_model():
    """The counterparty gets its normal model first; the override still lands on the planted customer."""
    profile = draw_true_profile(World(seed=11, institution=INSTITUTION), BUILTIN["retail_salaried"], "k")
    world = _linked_world({"profile": profile.to_dict(), "customer": 1})
    counterparty, planted = world.customers
    by_customer = {m.customer.customer_id: m.rules for m in world._normal_models}
    assert by_customer[planted.customer_id] == activity.rules_for(profile)
    assert by_customer[counterparty.customer_id] == tuple(DEFAULT_RETAIL_RULES)
    assert world._override_customer == planted.customer_id
    world.build()  # the intervention's replace="cash_deposits" still resolves


def test_an_override_whose_customer_never_gets_a_normal_model_is_not_applied():
    profile = draw_true_profile(World(seed=11, institution=INSTITUTION), BUILTIN["retail_salaried"], "k")
    world = _linked_world({"profile": profile.to_dict(), "customer": 5})
    assert world._override_customer is None
    assert all(m.rules == tuple(DEFAULT_RETAIL_RULES) for m in world._normal_models)


@seatbelt_only
def test_the_sandbox_build_reports_which_customer_got_the_override(tmp_path):
    from redflag_sim.stage_b.episode import run_build

    profile = draw_true_profile(World(seed=11, institution=INSTITUTION), BUILTIN["retail_salaried"], "k")
    run = run_build(LINKED_POSITIVE, tmp_path / "b", institution=INSTITUTION,
                    normal_override={"profile": profile.to_dict(), "customer": 1})
    assert run.ok, run.error
    customers = (run.world_dir / "observable" / "customers.csv").read_text().splitlines()
    assert run.meta["override_customer"] == customers[2].split(",")[0]
    missed = run_build(LINKED_POSITIVE, tmp_path / "m", institution=INSTITUTION,
                       normal_override={"profile": profile.to_dict(), "customer": 5})
    assert missed.ok and missed.meta["override_customer"] is None


# --------------------------------------------------------------------------- check key
def test_check_key_is_order_insensitive_and_covers_every_input(monkeypatch):
    dets = [("rf_a", 1, "a" * 64), ("rf_b", 2, "b" * 64)]
    temps = [("retail_salaried", 1, "c" * 64), ("small_business", 1, "d" * 64)]
    key = check_key(dets, temps, 3, "e" * 64)
    assert key == check_key(list(reversed(dets)), list(reversed(temps)), 3, "e" * 64)
    assert len(key) == 64
    variants = {
        check_key([("rf_a", 2, "a" * 64), dets[1]], temps, 3, "e" * 64),
        check_key([("rf_a", 1, "f" * 64), dets[1]], temps, 3, "e" * 64),
        check_key(dets, [("retail_salaried", 2, "c" * 64), temps[1]], 3, "e" * 64),
        check_key(dets, temps[:1], 3, "e" * 64),
        check_key(dets, temps, 4, "e" * 64),
        check_key(dets, temps, 3, "f" * 64),
    }
    monkeypatch.setattr(activity, "GENERATION_RULES_VERSION", activity.GENERATION_RULES_VERSION + 1)
    variants.add(check_key(dets, temps, 3, "e" * 64))
    assert key not in variants
    assert len(variants) == 7
