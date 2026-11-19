"""The Stage B run pipeline end to end, offline: a fixture author writes each slot's script."""

from __future__ import annotations

import csv
import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from redflag_sim.stage_b import generator, pipeline
from redflag_sim.stage_b.accept import ApprovedDetector
from redflag_sim.stage_b.bundle import DESCRIPTIONS, data_dictionary
from redflag_sim.stage_b.pipeline import (
    COMPLETE,
    FAILED,
    SHORT,
    RunError,
    guard,
    run_stage_b,
)
from redflag_sim.stage_b.spec import Allocation, Relaxation, RunSpec, Slot, SlotFlag
from redflag_sim.world.export import COLUMNS
from redflag_sim.world.institution import Profile

from .conftest import FIXTURES, REPO, _simple_card

STRUCT_TEMPLATE = (FIXTURES / "structuring_episode.py").read_text()
TWO_FLAG_TEMPLATE = (FIXTURES / "two_flag_episode.py").read_text()
STRUCT = {"n_deposits": 4, "window_days": 4, "deposit_amount": 9000, "n_accounts": 2, "n_branches": 2}
FUNNEL = {"n_deposits": 5, "n_states": 2, "deposit_amount": 4000, "window_days": 10,
          "outflow_channel": "WIRE_OUT", "outflow_ratio": 0.9, "outflow_delay_days": 2}
FLAGS = ("rf_cash_structuring", "rf_funnel_account")


def _single(index: int, seed: int) -> Slot:
    return Slot(index=index, flags=(SlotFlag(FLAGS[0], STRUCT, date(2025, 3, 3), date(2025, 3, 9)),),
                arrangement="single", timing="single", history_start=date(2024, 7, 1), seed=seed,
                branch_seed=2222, period_end=date(2025, 6, 30))


def _double(index: int, seed: int) -> Slot:
    return Slot(index=index, flags=(SlotFlag(FLAGS[0], STRUCT, date(2025, 1, 6), date(2025, 1, 12)),
                                    SlotFlag(FLAGS[1], FUNNEL, date(2025, 2, 24), date(2025, 4, 3))),
                arrangement="same_customer", timing="sequential", history_start=date(2024, 7, 1), seed=seed,
                branch_seed=2222, min_gap_days=37, period_end=date(2025, 6, 30))


#: Three clean single-flag slots and one two-flag slot whose fixture never passes acceptance
#: (the funnel detector cites ordinary activity around it), so the run comes out short.
SLOTS = (_single(0, 3333), _single(1, 4444), _double(2, 1111), _single(3, 5555))
SINGLES = (_single(0, 3333), _single(1, 4444), _single(2, 6666), _single(3, 5555))
RELAXED = Relaxation("infeasible_stratum", "rf_funnel_account in slot 2: used the full ranges", FLAGS[1], 2)


def planner(spec, approved, institution, work_dir):
    return Allocation(SLOTS, (RELAXED,))


def singles(spec, approved, institution, work_dir):
    return Allocation(SINGLES)


class FixtureAuthor:
    """Writes the fixture episode for the slot in ``slot.json``, with the slot's seed."""

    label = "fixture"

    def __init__(self):
        self.slots: list[int] = []

    def run(self, *, system_prompt, message, workspace, tools):
        slot = Slot.from_dict(json.loads((workspace / "slot.json").read_text()))
        self.slots.append(slot.index)
        template = STRUCT_TEMPLATE if len(slot.flags) == 1 else TWO_FLAG_TEMPLATE
        seed_line = next(line for line in template.splitlines() if line.startswith("SEED = "))
        (workspace / "episode.py").write_text(template.replace(seed_line, f"SEED = {slot.seed}"))
        return "done"


def _spec(**overrides) -> RunSpec:
    values = {"run_id": "run-fixture", "flag_ids": FLAGS, "n_episodes": 4, "period_start": date(2024, 7, 1),
              "period_end": date(2025, 6, 30), "seed": 77, "background_size": 12}
    values.update(overrides)
    return RunSpec(**values)


def _approved(cards_root: Path) -> list[ApprovedDetector]:
    from redflag_sim.cards import load_card

    return [ApprovedDetector.from_files(load_card(cards_root / f), cards_root / f / "detector.sql") for f in FLAGS]


@pytest.fixture
def cards_root(tmp_path):
    root = tmp_path / "cards"
    for flag in FLAGS:
        shutil.copytree(REPO / "cards" / flag, root / flag)
    return root


def _run(run_dir, approved, author=None, *, plan=singles, **kwargs):
    return run_stage_b(_spec(), approved, author or FixtureAuthor(), run_dir, institution=Profile.default(),
                       planner=plan, **kwargs)


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("run")
    root = tmp / "cards"
    for flag in FLAGS:
        shutil.copytree(REPO / "cards" / flag, root / flag)
    author = FixtureAuthor()
    result = _run(tmp / "run", _approved(root), author, plan=planner, model="fake:model", backend="fixture")
    return result, author


def test_four_slots_and_two_cards_run_end_to_end(finished):
    result, author = finished
    assert result.status == SHORT, (result.problems, [r.reasons for r in result.records])
    assert author.slots == [0, 1, 2, 2, 2, 3]
    assert [r.status for r in result.records] == ["accepted", "accepted", "failed", "accepted"]
    assert all(c.ok for c in result.checks) and len(result.checks) == 4
    bundle = result.bundle_dir
    assert sorted(p.name for p in (bundle / "observable").iterdir()) == sorted(
        [f"{t}.csv" for t in COLUMNS] + ["data_dictionary.md"])
    episodes = ["episode_001", "episode_002", "episode_004"]
    assert sorted(p.name for p in (bundle / "investigator").iterdir()) == episodes
    for ep in episodes:
        assert sorted(p.name for p in (bundle / "investigator" / ep).iterdir()) == sorted(
            [f"{t}.csv" for t in COLUMNS] + ["candidates.md"])
    assert sorted(p.name for p in (bundle / "scripts").iterdir()) == [f"{e}.py" for e in episodes]
    assert sorted(p.name for p in (bundle / "answer").iterdir()) == [
        "HOW_TO_EVALUATE.md", "answer_key.csv", "candidates.csv", "episodes.csv", "evidence.csv",
        "ground_truth.csv", "institution.json", "masked.csv"]
    key = (bundle / "answer" / "answer_key.csv").read_text().splitlines()
    assert len(key) == 1 + 3
    report = (bundle / "report.md").read_text()
    assert "Short" in report and "3 of 4 planned (short by 1)" in report
    assert "slot_002 (rf_cash_structuring, rf_funnel_account): failed after 3 attempt(s)" in report
    assert "Settings range widened: rf_funnel_account in slot 2" in report


def test_nothing_from_the_answer_key_reaches_observable_or_investigator_files(finished):
    result, _ = finished
    bundle = result.bundle_dir
    secrets = list(FLAGS) + ["evidence"]
    for folder in [bundle / "observable", *(bundle / "investigator").iterdir()]:
        for path in folder.iterdir():
            text = path.read_text().lower()
            assert not any(s in text for s in secrets), path
    candidates = (bundle / "investigator" / "episode_001" / "candidates.md").read_text()
    assert "## C01" in candidates and "## C02" in candidates


def test_the_manifest_records_versions_and_profiles(finished):
    result, _ = finished
    manifest = json.loads((result.bundle_dir / "manifest.json").read_text())
    assert manifest["format_version"] == 1
    assert manifest["package_version"] not in ("", "unknown")
    assert manifest["institution"] == {"version": 0, "sha256": Profile.default().sha256()}
    assert manifest["profile_set"]["sha256"] is None and manifest["profile_set"]["status"]
    assert [c["flag_id"] for c in manifest["cards"]] == list(FLAGS)
    assert all(len(c["detector_sha256"]) == 64 and len(c["card_sha256"]) == 64 for c in manifest["cards"])
    assert (manifest["model"], manifest["backend"]) == ("fake:model", "fixture")
    assert manifest["run_spec"]["run_id"] == "run-fixture"
    episodes = (result.bundle_dir / "answer" / "episodes.csv").read_text().splitlines()
    assert episodes[1].split(",")[2:4] == ["single", "single"]
    assert episodes[1].split(",")[5] == "3333" and episodes[3].split(",")[0] == "episode_004"


def test_the_data_dictionary_covers_every_column():
    assert {t: set(c) for t, c in DESCRIPTIONS.items()} == {t: set(c) for t, c in COLUMNS.items()}
    text = data_dictionary()
    assert all(f"`{c}`" in text for cols in COLUMNS.values() for c in cols)


def test_a_killed_run_resumes_without_regenerating_finished_slots(tmp_path, cards_root, monkeypatch):
    approved = _approved(cards_root)
    calls = []

    def dying(slot, *args, **kwargs):
        if slot.index == 2:
            raise KeyboardInterrupt
        calls.append(slot.index)
        return generator.generate_episode(slot, *args, **kwargs)

    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path / "run", approved, generate=dying)
    assert calls == [0, 1]
    author = FixtureAuthor()
    result = _run(tmp_path / "run", approved, author)
    assert author.slots == [2, 3]
    assert result.status == COMPLETE and len(result.accepted) == 4


def test_a_card_changed_mid_run_fails_the_run(tmp_path, cards_root):
    approved = _approved(cards_root)

    def tampering(slot, *args, **kwargs):
        if slot.index == 1:
            detector = cards_root / FLAGS[0] / "detector.sql"
            detector.write_text(detector.read_text() + "\n-- edited\n")
        return generator.generate_episode(slot, *args, **kwargs)

    result = _run(tmp_path / "run", approved, generate=tampering)
    assert result.status == FAILED and result.bundle_dir is None
    assert any("changed during the run" in p and FLAGS[0] in p for p in result.problems)
    assert "Failed" in (tmp_path / "run" / "report.md").read_text()


def test_a_card_changed_before_the_run_is_refused(tmp_path, cards_root):
    approved = _approved(cards_root)
    (cards_root / FLAGS[1] / "detector.sql").write_text("SELECT 1")
    with pytest.raises(RunError, match="changed since approval: rf_funnel_account"):
        _run(tmp_path / "run", approved)


def test_a_rerun_with_another_spec_is_refused(tmp_path, cards_root, monkeypatch):
    approved = _approved(cards_root)
    monkeypatch.setattr(pipeline, "plan_run", planner)
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "spec.json").write_text(json.dumps(_spec(seed=1).to_dict(), indent=2, sort_keys=True))
    with pytest.raises(RunError, match="different run spec"):
        _run(tmp_path / "run", approved)


def test_unapproved_cards_are_refused_and_unrunnable_ones_left_out(cards_root):
    approved = _approved(cards_root)
    with pytest.raises(RunError, match="not approved"):
        guard(_spec(flag_ids=(*FLAGS, "rf_other")), approved, Profile.default())
    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c != "CASH_DEPOSIT"]
    no_cash = Profile.from_dict(data)
    p2p = ApprovedDetector(_simple_card("rf_p2p_inflows", "P2P_IN"), cards_root / FLAGS[0] / "detector.sql", "x")
    narrowed, left_out = guard(_spec(flag_ids=(*FLAGS, "rf_p2p_inflows")), [*approved, p2p], no_cash)
    assert narrowed.flag_ids == ("rf_p2p_inflows",)
    assert [r.flag_id for r in left_out] == list(FLAGS)
    assert all(r.kind == "not_available" and "not available at this institution" in r.detail
               and "cash deposits" in r.detail for r in left_out)
    with pytest.raises(RunError, match="none of the targeted red flags can run"):
        guard(_spec(), approved, no_cash)


def test_the_run_command_is_refused_until_the_institution_is_confirmed(tmp_path, monkeypatch, capsys):
    from redflag_sim import cli
    from redflag_sim.app.store import HOME_ENV

    monkeypatch.setenv(HOME_ENV, str(tmp_path / "home"))
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(_spec().to_dict()))
    monkeypatch.setattr(pipeline, "run_stage_b", lambda *a, **k: pytest.fail("the run must not start"))
    assert cli.main(["run", str(spec)]) == 2
    assert "Confirm the institution settings" in capsys.readouterr().out


def test_a_card_change_stops_the_run_before_more_model_calls(tmp_path, cards_root):
    approved = _approved(cards_root)
    calls = []

    def tampering(slot, *args, **kwargs):
        calls.append(slot.index)
        if slot.index == 0:
            detector = cards_root / FLAGS[0] / "detector.sql"
            detector.write_text(detector.read_text() + "\n-- edited\n")
        return generator.generate_episode(slot, *args, **kwargs)

    result = _run(tmp_path / "run", approved, generate=tampering)
    assert calls == [0] and result.status == FAILED
    assert not (tmp_path / "run" / "bundle").exists()


def test_a_refused_start_pins_nothing(tmp_path, cards_root):
    approved = _approved(cards_root)
    with pytest.raises(RunError):
        run_stage_b(_spec(flag_ids=(*FLAGS, "rf_other")), approved, FixtureAuthor(), tmp_path / "run",
                    institution=Profile.default(), planner=singles)
    assert not (tmp_path / "run").exists()


def test_approved_cards_the_institution_cant_run_are_left_out_not_refused(cards_root):
    approved = _approved(cards_root)
    reasons = ["Condition 2 counts only person-to-person transfers in, which this institution doesn't offer."]
    narrowed, left_out = guard(_spec(flag_ids=(*FLAGS, "rf_p2p_inflows")), approved, Profile.default(),
                               {"rf_p2p_inflows": reasons})
    assert narrowed.flag_ids == FLAGS
    assert [(r.kind, r.flag_id) for r in left_out] == [("not_available", "rf_p2p_inflows")]
    assert reasons[0] in left_out[0].detail


def test_the_generator_workspace_holds_the_runs_profile(finished):
    result, _ = finished
    saved = json.loads((result.run_dir / "workspaces" / "slot_000" / "institution.json").read_text())
    assert Profile.from_dict(saved).sha256() == Profile.default().sha256()


def test_combined_rows_are_sorted_by_id(finished):
    result, _ = finished
    for folder in [result.bundle_dir / "observable", *(result.bundle_dir / "investigator").iterdir()]:
        for table, key in (("customers", "customer_id"), ("accounts", "account_id")):
            ids = [line.split(",")[0] for line in (folder / f"{table}.csv").read_text().splitlines()[1:]]
            assert ids == sorted(ids), (folder, table)


def test_a_masked_two_flag_episode_reaches_the_bundle(tmp_path, cards_root):
    import importlib.util

    from redflag_sim.stage_b.accept import MASKED, AcceptResult, Label, Masked
    from redflag_sim.stage_b.generator import AttemptRecord, SlotOutcome
    from redflag_sim.world.export import export
    from redflag_sim.world.measure import read_csv

    approved = _approved(cards_root)
    slots = (_single(0, 3333), _double(1, 1111))

    def fake(slot, approved, workspace, author, *, run_dir, institution):
        if len(slot.flags) == 1:
            return generator.generate_episode(slot, approved, workspace, author, run_dir=run_dir,
                                              institution=institution)
        spec = importlib.util.spec_from_file_location("two_flag", FIXTURES / "two_flag_episode.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        world_dir = run_dir / "attempt_1" / "build" / "sandbox" / "work" / "out" / "world"
        export(module.build(), world_dir)
        shutil.copyfile(FIXTURES / "two_flag_episode.py", run_dir / "episode.py")
        tags: dict[str, list[str]] = {}
        for row in read_csv(world_dir / "answer" / "evidence.csv"):
            tags.setdefault(row["tag"], []).append(row["txn_id"])
        labels = tuple(Label(f, 1, "0" * 64, tuple(sorted(t)), (), (), "2025-01-06", "2025-04-03", {"x": 1}, 0.9)
                       for f, t in sorted(tags.items()))
        result = AcceptResult(MASKED, labels=labels, masked=(Masked("rf_other", "another red flag fired"),),
                              record={"attempt": 1})
        return SlotOutcome(slot, MASKED, (AttemptRecord(1, MASKED, ()),), result, run_dir / "episode.py")

    result = run_stage_b(_spec(n_episodes=2), approved, FixtureAuthor(), tmp_path / "run",
                         institution=Profile.default(), planner=lambda *a: Allocation(slots), generate=fake)
    assert result.status == COMPLETE, result.problems
    answer = result.bundle_dir / "answer"
    key = [line.split(",")[:2] for line in (answer / "answer_key.csv").read_text().splitlines()[1:]]
    assert key == [["episode_001", FLAGS[0]], ["episode_002", FLAGS[0]], ["episode_002", FLAGS[1]]]
    assert (answer / "masked.csv").read_text().splitlines()[1] == "episode_002,rf_other,another red flag fired"
    with (answer / "ground_truth.csv").open() as handle:
        truth = list(csv.DictReader(handle))
    assert [(t["episode_id"], t["red_flag"], t["status"], t["only_flag_in_episode"]) for t in truth] == [
        ("episode_001", "Cash structuring", "label", "yes"),
        ("episode_002", "Cash structuring", "label", "no"),
        ("episode_002", "Funnel account", "label", "no"),
        ("episode_002", "Other", "masked (don't score)", "no"),
    ]
    assert truth[2]["window_end"] == "2025-04-03" and truth[2]["alerts_count_until"] == "2025-05-03"
    assert truth[3]["evidence_txn_ids"] == "" and truth[3]["customer_ids"]
    episodes = (answer / "episodes.csv").read_text().splitlines()
    assert episodes[2].split(",")[2:4] == ["same_customer", "sequential"]
    assert "episode_002: rf_other" in (result.bundle_dir / "report.md").read_text()


def test_the_ground_truth_matches_the_answer_key_and_explains_itself(finished):
    result, _ = finished
    answer = result.bundle_dir / "answer"
    with (answer / "ground_truth.csv").open() as handle:
        truth = list(csv.DictReader(handle))
    with (answer / "answer_key.csv").open() as handle:
        key = list(csv.DictReader(handle))
    candidates = dict(line.split(",") for line in (answer / "candidates.csv").read_text().splitlines()[1:])
    assert len(truth) == len(key) == 3
    for t, k in zip(truth, key, strict=True):
        assert (t["episode_id"], t["flag_id"], t["evidence_txn_ids"]) == (k["episode_id"], k["flag_id"],
                                                                           k["evidence_txn_ids"])
        assert candidates[t["candidate_id"]] == t["flag_id"]
        assert t["status"] == "label" and t["only_flag_in_episode"] == "yes"
        assert int(t["n_evidence_txns"]) == len(t["evidence_txn_ids"].split(";"))
        assert t["citation"].startswith("31 CFR") and "deposits" in t["statement"]
        assert t["statement"].startswith("A customer breaks cash")
    guide = (answer / "HOW_TO_EVALUATE.md").read_text()
    assert "Never load it into the system you are testing" in guide
    assert "3 episode(s) and 3 labelled red flag(s)" in guide
    assert "| Cash structuring (`rf_cash_structuring`) |" in guide and "| 3 | 3 |" in guide
    assert "alerts_count_until" in guide and "masked (don't score)" in guide
