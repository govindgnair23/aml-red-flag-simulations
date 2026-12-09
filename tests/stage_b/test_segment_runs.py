"""Stage B on customer segments (R91a, R92a, R93, R94): fit, allocation, slot profiles, checks, bundle."""

from __future__ import annotations

import dataclasses
import json
import shutil
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from redflag_sim.cards import load_card
from redflag_sim.sandbox import sandbox_mode
from redflag_sim.sandbox.seatbelt import available as seatbelt_available
from redflag_sim.segments import fit
from redflag_sim.segments.builtin import BUILTIN
from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.segments.truth import TrueProfile
from redflag_sim.segments.vocabulary import SETTINGS
from redflag_sim.stage_b import pipeline
from redflag_sim.stage_b.accept import ApprovedDetector
from redflag_sim.stage_b.allocate import AllocationError, FlagProfile, allocate
from redflag_sim.stage_b.combine import CombineError, Source, combine, read_tables
from redflag_sim.stage_b.episode import run_build, run_episode
from redflag_sim.stage_b.generator import generate_episode
from redflag_sim.stage_b.pipeline import COMPLETE, RunError, run_stage_b
from redflag_sim.stage_b.spec import (
    MAX_SLOT_PROFILES,
    Allocation,
    RunSpec,
    SegmentRef,
    Slot,
    SlotFlag,
)
from redflag_sim.world.core import World, WorldInvariantError, use_slot_profiles
from redflag_sim.world.export import COLUMNS
from redflag_sim.world.institution import Profile

from .conftest import FIXTURES, REPO, _simple_card, make_spec

seatbelt_only = pytest.mark.skipif(
    sandbox_mode() != "seatbelt" or not seatbelt_available(), reason="needs the macOS Seatbelt sandbox"
)

RETAIL, BUSINESS = BUILTIN["retail_salaried"], BUILTIN["small_business"]
SEGMENTS = (RETAIL, BUSINESS)
PROFILED = (FIXTURES / "profiled_structuring.py").read_text()
STRUCT, FUNNEL = "rf_cash_structuring", "rf_funnel_account"
SHAPES = {STRUCT: (("deposit_burst", "cash_deposits"),), FUNNEL: (("regional_cash_and_wires", "cash_deposits"),)}


def _wire_only() -> SegmentTemplate:
    """Small importers: cash and card receipts, supplier wires abroad; no ATM, teller cash out or P2P."""
    data = BUSINESS.to_dict()
    data.update(segment_id="small_importer", name="Small importer", industries=["Clothing and Clothing Accessories Retailers"])
    data["settings"]["foreign_supplier_share"] = {"low": 0.2, "high": 0.4}
    data["settings"]["foreign_countries"] = ["CA", "MX"]
    return SegmentTemplate.from_dict(data)


def _ach_card():
    return _simple_card("rf_ach_inflows", "ACH_CREDIT")


@pytest.fixture
def no_slot_profiles():
    yield
    use_slot_profiles(None)


# ------------------------------------------------------------------------------ fit
def test_activity_kinds_of_the_repo_cards(structuring_card, funnel_card):
    assert fit.activity_kinds(structuring_card) == {"CASH_DEPOSIT"}
    funnel = fit.activity_kinds(funnel_card)
    assert {"CASH_DEPOSIT", "WIRE_OUT", "ATM_WITHDRAWAL", "CASH_WITHDRAWAL", "P2P_OUT"} <= funnel
    assert "FOREIGN" not in funnel
    # A condition is met by any one of its alternatives: the outflow condition lists four.
    assert frozenset({"WIRE_OUT", "ATM_WITHDRAWAL", "CASH_WITHDRAWAL", "P2P_OUT"}) in fit.condition_kinds(funnel_card)
    assert fit.fits(structuring_card, RETAIL) == [] and fit.fits(structuring_card, BUSINESS) == []
    assert fit.fits(funnel_card, RETAIL) == []
    assert fit.supported(funnel_card, RETAIL, "c4") == {"ATM_WITHDRAWAL"}
    assert fit.supported(funnel_card, _wire_only(), "c4") == {"WIRE_OUT"}
    (reason,) = fit.fits(funnel_card, BUSINESS)
    assert reason.startswith("Small business customers have no ") and "wires sent" in reason


def test_foreign_joins_a_condition_only_for_a_non_us_counterparty():
    card = _simple_card("rf_foreign_wires", "WIRE_OUT", "debit")
    dims = list(card.variation_dimensions)
    dims[0] = dataclasses.replace(dims[0], measure={**dims[0].measure, "counterparty_country": "IR"})
    foreign = dataclasses.replace(card, variation_dimensions=tuple(dims))
    assert "FOREIGN" not in fit.activity_kinds(card)
    assert fit.activity_kinds(foreign) == {"WIRE_OUT", "FOREIGN"}
    assert fit.fits(foreign, _wire_only()) == []
    reasons = fit.fits(foreign, RETAIL)
    assert any("wires sent to or from other countries" in r for r in reasons), reasons


# ----------------------------------------------------------------------- allocation
def _slots_of(allocation: Allocation, flag: str) -> list[Slot]:
    return [s for s in allocation.slots if flag in s.flag_ids]


def test_a_flag_is_only_allocated_to_segments_it_fits(profiles):
    spec = make_spec([STRUCT, FUNNEL], n=8, k=4, min_multi=0, max_flags=1)
    allocation = allocate(spec, profiles, segments=SEGMENTS)
    assert {s.segment_id for s in _slots_of(allocation, FUNNEL)} == {"retail_salaried"}
    assert {s.segment_id for s in _slots_of(allocation, STRUCT)} == {"retail_salaried", "small_business"}
    # A flag left out of a segment by the user is never placed there.
    kept = allocate(spec, profiles, segments=SEGMENTS, left_out={STRUCT: ["small_business"]})
    assert {s.segment_id for s in _slots_of(kept, STRUCT)} == {"retail_salaried"}


def test_a_flag_fitting_no_segment_is_refused_with_the_reason(profiles):
    spec = make_spec([STRUCT, FUNNEL], n=4)
    with pytest.raises(AllocationError) as caught:
        allocate(spec, profiles, segments=(BUSINESS,))
    message = str(caught.value)
    assert "Funnel account fits none of this run's segments" in message
    assert "Small business customers have no " in message and "Cash structuring" not in message
    with pytest.raises(AllocationError, match="Cash structuring fits none.*you chose to leave it out"):
        allocate(spec, profiles, segments=SEGMENTS, left_out={STRUCT: ["retail_salaried", "small_business"]})


def test_slot_profiles_are_drawn_from_the_slot_segment_and_reproducible(profiles):
    spec = make_spec([STRUCT, FUNNEL], n=6, min_multi=1, segments=())
    first = allocate(spec, profiles, segments=SEGMENTS)
    again = allocate(spec, profiles, segments=tuple(reversed(SEGMENTS)))
    assert first == again
    by_id = {t.segment_id: t for t in SEGMENTS}
    ids = []
    for slot in first.slots:
        assert len(slot.profiles) == MAX_SLOT_PROFILES
        for raw in slot.profiles:
            profile = TrueProfile.from_dict(raw)
            assert profile.segment_id == slot.segment_id
            assert profile.template_version == by_id[slot.segment_id].version
            assert profile.customer_type == by_id[slot.segment_id].customer_type
            ids.append(profile.profile_id)
    assert len(set(ids)) == len(ids)
    # Slots round-trip with their segment and profiles; runs without segments keep the old form.
    for slot in first.slots:
        assert Slot.from_dict(json.loads(json.dumps(slot.to_dict()))) == slot
    plain = allocate(spec, profiles)
    assert all(s.segment_id is None and not s.profiles for s in plain.slots)
    assert all("segment_id" not in s.to_dict() and "profiles" not in s.to_dict() for s in plain.slots)


def test_a_funnel_slot_in_a_wire_only_segment_uses_wire_outflows(profiles):
    spec = make_spec([FUNNEL], n=4, k=4)
    wire = allocate(spec, profiles, segments=(_wire_only(),))
    assert [s.flag(FUNNEL).settings["outflow_channel"] for s in wire.slots] == ["WIRE_OUT"] * 4
    atm = allocate(spec, profiles, segments=(RETAIL,))
    assert [s.flag(FUNNEL).settings["outflow_channel"] for s in atm.slots] == ["ATM_WITHDRAWAL"] * 4
    # Without segments the channels are stratified over every value, as before.
    assert len({s.flag(FUNNEL).settings["outflow_channel"] for s in allocate(spec, profiles).slots}) > 1


def test_the_last_resort_fallback_stays_inside_the_slot_segment(profiles):
    from redflag_sim.stage_b.feasibility import (
        FeasibilityError,
        ProbeOutcome,
        probe_flag,
    )

    spec = make_spec([FUNNEL], n=1)
    wire_only = _wire_only()
    flag = allocate(spec, profiles, segments=(wire_only,)).slots[0].flag(FUNNEL)
    tried = []

    def off_segment_only(flag_id, settings):  # every in-segment (wire) vector fails; anything else passes
        tried.append(dict(settings))
        return ProbeOutcome(settings.get("outflow_channel") not in (None, "WIRE_OUT") and len(settings) == 1)

    with pytest.raises(FeasibilityError, match="segment"):
        probe_flag(spec, profiles[FUNNEL].card, flag, 0, off_segment_only, bound=1,
                   institution=Profile.default(), template=wire_only)
    assert {"outflow_channel": "WIRE_OUT"} in tried
    assert not any(t.get("outflow_channel") in ("ATM_WITHDRAWAL", "CASH_WITHDRAWAL", "P2P_OUT") for t in tried)

    def wires_pass(flag_id, settings):
        return ProbeOutcome(settings == {"outflow_channel": "WIRE_OUT"})

    fixed, relaxations = probe_flag(spec, profiles[FUNNEL].card, flag, 0, wires_pass, bound=1,
                                    institution=Profile.default(), template=wire_only)
    assert fixed.settings == {"outflow_channel": "WIRE_OUT"} and relaxations[-1].kind == "infeasible_settings"


def test_two_flags_with_disjoint_segments_never_share_a_slot(profiles):
    both = {**profiles, "rf_ach_inflows": FlagProfile(_ach_card(), (("ach", None),))}
    assert fit.fits(_ach_card(), RETAIL) and not fit.fits(_ach_card(), BUSINESS)
    spec = make_spec([FUNNEL, "rf_ach_inflows"], n=6, min_multi=6)
    allocation = allocate(spec, both, segments=SEGMENTS)
    assert all(len(s.flags) == 1 for s in allocation.slots)
    assert any(r.kind == "multi_flag" and "sharing a segment" in r.detail for r in allocation.relaxations)
    for slot in allocation.slots:
        expected = "retail_salaried" if slot.flag_ids == (FUNNEL,) else "small_business"
        assert slot.segment_id == expected
    # Flags that share a segment still share slots, in that segment.
    shared = allocate(make_spec([FUNNEL, STRUCT], n=4, min_multi=2), profiles, segments=SEGMENTS)
    multi = [s for s in shared.slots if len(s.flags) > 1]
    assert multi and {s.segment_id for s in multi} == {"retail_salaried"}


def test_repeated_placements_are_balanced_over_segments(profiles):
    for k in (2, 3, 4, 5):
        spec = make_spec([STRUCT], n=k, k=k, min_multi=0)
        counts = Counter(s.segment_id for s in allocate(spec, profiles, segments=SEGMENTS).slots)
        assert set(counts) == {"retail_salaried", "small_business"}
        assert abs(counts["retail_salaried"] - counts["small_business"]) <= 1
    # With an odd count, which segment gets the extra placement comes from a named draw.
    extra = {Counter(s.segment_id for s in allocate(make_spec([STRUCT], n=3, k=3, min_multi=0, seed=seed),
                                                   profiles, segments=SEGMENTS).slots).most_common(1)[0][0]
             for seed in range(12)}
    assert extra == {"retail_salaried", "small_business"}


# ------------------------------------------------------------------ world core (index)
def _profiles(n: int = 2) -> list[dict]:
    world = World(seed=5)
    from redflag_sim.segments.truth import draw_true_profile

    return [draw_true_profile(world, RETAIL, f"slot/0/profile/{j}").to_dict() for j in range(n)]


def test_a_slot_profile_index_makes_one_customer(no_slot_profiles):
    pinned = _profiles()
    use_slot_profiles(pinned)
    world = World(seed=9)
    customer = world.add_profiled_customer(1, history_start="2024-07-01", end="2024-12-31")
    assert world.true_profiles[customer.customer_id].to_dict() == pinned[1]
    with pytest.raises(WorldInvariantError, match="already used"):
        world.add_profiled_customer(1, history_start="2024-07-01", end="2024-12-31")
    with pytest.raises(WorldInvariantError, match="does not exist"):
        world.add_profiled_customer(2, history_start="2024-07-01", end="2024-12-31")
    with pytest.raises(WorldInvariantError, match="must come from the slot's profiles"):
        world.add_profiled_customer(pinned[1], history_start="2024-07-01", end="2024-12-31")
    other = _profiles(3)[2]
    with pytest.raises(WorldInvariantError, match="must come from the slot's profiles"):
        world.add_profiled_customer(other, history_start="2024-07-01", end="2024-12-31")
    # The trusted path: a pinned profile passed whole is bound to its unused index.
    world.add_profiled_customer(pinned[0], history_start="2024-07-01", end="2024-12-31")
    with pytest.raises(WorldInvariantError, match="already used"):
        world.add_profiled_customer(0, history_start="2024-07-01", end="2024-12-31")
    use_slot_profiles(None)
    with pytest.raises(WorldInvariantError, match="no slot profiles are pinned"):
        World(seed=9).add_profiled_customer(0, history_start="2024-07-01", end="2024-12-31")


# ----------------------------------------------------------------- sandboxed episodes
def _fill(template: str, slot: Slot) -> str:
    flag = slot.flag(STRUCT)
    values = {
        "SEED = ": f"SEED = {slot.seed}",
        "BRANCH_SEED = ": f"BRANCH_SEED = {slot.branch_seed}",
        "HISTORY = ": f"HISTORY = ({slot.history_start.isoformat()!r}, {slot.period_end.isoformat()!r})",
        "WINDOW = ": (f"WINDOW = (date.fromisoformat({flag.window_start.isoformat()!r}), "
                      f"date.fromisoformat({flag.window_end.isoformat()!r}))"),
        "SETTINGS = ": f"SETTINGS = {flag.settings!r}",
    }
    lines = []
    for line in template.splitlines():
        prefix = next((p for p in values if line.startswith(p)), None)
        lines.append(values[prefix] if prefix else line)
    return "\n".join(lines) + "\n"


def _knob(text: str, name: str) -> str:
    return text.replace(f"{name} = False", f"{name} = True")


def _slot(index: int = 0, segment: SegmentTemplate = RETAIL, seed: int = 3333) -> Slot:
    settings = {"n_deposits": 4, "window_days": 4, "deposit_amount": 9000, "n_accounts": 1, "n_branches": 2}
    plain = Slot(index=index, flags=(SlotFlag(STRUCT, settings, date(2025, 3, 3), date(2025, 3, 9)),),
                 arrangement="single", timing="single", history_start=date(2024, 7, 1), seed=seed,
                 branch_seed=2222, period_end=date(2025, 6, 30))
    from redflag_sim.stage_b.allocate import slot_profiles

    return dataclasses.replace(plain, segment_id=segment.segment_id, profiles=slot_profiles(plain, segment))


def _episode(tmp_path: Path, structuring_card, text: str, slot: Slot | None = None):
    slot = slot or _slot()
    tmp_path.mkdir(parents=True, exist_ok=True)
    script = tmp_path / "episode.py"
    script.write_text(_fill(text, slot))
    return run_episode(script, slot, {STRUCT: structuring_card}, tmp_path / "build", institution=Profile.default())


@seatbelt_only
def test_a_profiled_episode_passes_its_checks(tmp_path, structuring_card):
    report = _episode(tmp_path, structuring_card, PROFILED)
    assert report.ok, report.problems


@seatbelt_only
def test_an_episode_customer_without_a_slot_profile_is_feedback(tmp_path, structuring_card):
    report = _episode(tmp_path, structuring_card, _knob(PROFILED, "NO_PROFILE"))
    assert report.built
    problems = [p for p in report.problems if "was not created from one of the slot's profiles" in p]
    assert len(problems) == 1, report.problems
    assert "world.add_profiled_customer(n, history_start=..., end=...)" in problems[0]
    reused = _episode(tmp_path / "reuse", structuring_card, _knob(PROFILED, "REUSE"))
    assert not reused.built and "slot profile 0 is already used" in reused.error


@seatbelt_only
def test_changed_ordinary_activity_is_feedback(tmp_path, structuring_card):
    report = _episode(tmp_path, structuring_card, _knob(PROFILED, "CHANGE_NORMAL"))
    assert report.built
    problems = [p for p in report.problems if "no longer matches slot profile 0" in p]
    assert len(problems) == 1, report.problems
    assert SETTINGS["card_purchases_per_month"].label in problems[0]
    assert "apply_normal_model" in problems[0]


@seatbelt_only
def test_ordinary_activity_that_ends_early_is_feedback(tmp_path, structuring_card):
    """Measured over the slot's whole history period: the missing last months are a shortfall."""
    report = _episode(tmp_path, structuring_card, _knob(PROFILED, "EARLY_END"))
    assert report.built
    problems = [p for p in report.problems if "no longer matches slot profile 0" in p]
    assert len(problems) == 1, report.problems
    assert "No ordinary activity in 2 month(s)" in problems[0]


@seatbelt_only
def test_changed_declared_fields_are_feedback(tmp_path, structuring_card):
    report = _episode(tmp_path, structuring_card, _knob(PROFILED, "REDECLARE"))
    assert report.built
    problems = [p for p in report.problems if "declared" in p and "slot profile 0" in p]
    assert len(problems) == 1, report.problems
    assert "pilot" in problems[0] and "occupation" in problems[0] and "expected monthly volume" in problems[0]


@seatbelt_only
@pytest.mark.parametrize("knob", ["LEAK_PROFILE", "LEAK_LABEL"])
def test_a_profile_id_or_flag_name_in_an_episode_memo_is_refused(tmp_path, structuring_card, knob):
    """The in-sandbox export refuses it (feedback to the generator); combine refuses it again in the
    parent, for a script whose tables were written some other way."""
    leaky = _episode(tmp_path / "leaky", structuring_card, _knob(PROFILED, knob))
    assert not leaky.built and "would leak" in leaky.error, leaky.error
    good = _episode(tmp_path / "good", structuring_card, PROFILED)
    assert good.ok, good.problems
    world = tmp_path / "copy"
    shutil.copytree(good.world_dir, world)
    profile_id = good.slot.profiles[0]["profile_id"]
    note = f"ref {profile_id}" if knob == "LEAK_PROFILE" else "Cash Structuring run"
    transactions = world / "observable" / "transactions.csv"
    lines = transactions.read_text().splitlines()
    lines[1] = lines[1] + note  # the memo is the last column
    transactions.write_text("\n".join(lines) + "\n")
    with pytest.raises(CombineError, match="would leak"):
        combine([Source("episode_001", world)], tmp_path / "out", tags=[STRUCT, FUNNEL])


class ProfiledAuthor:
    """Writes the profiled fixture for every slot holding only the structuring flag; nothing otherwise."""

    label = "fixture"

    def __init__(self):
        self.slots: list[int] = []

    def run(self, *, system_prompt, message, workspace, tools):
        slot = Slot.from_dict(json.loads((workspace / "slot.json").read_text()))
        self.slots.append(slot.index)
        if slot.flag_ids == (STRUCT,):
            (workspace / "episode.py").write_text(_fill(PROFILED, slot))
        return "done"


@seatbelt_only
def test_the_sandbox_gets_only_the_slot_profiles(tmp_path, structuring_card):
    cards_root = _cards_root(tmp_path)
    approved = _approved(cards_root, [STRUCT])
    mine, other = _slot(0), _slot(1, seed=4444)
    outcome = generate_episode(mine, approved, tmp_path / "ws", ProfiledAuthor(), run_dir=tmp_path / "run",
                               institution=Profile.default())
    assert outcome.accepted, outcome.reasons
    # The generator's workspace: this slot's profiles, no other slot's.
    slot_json = json.loads((tmp_path / "ws" / "slot.json").read_text())
    assert slot_json["profiles"] == [dict(p) for p in mine.profiles]
    other_ids = [p["profile_id"] for p in other.profiles]
    for path in (tmp_path / "ws").rglob("*"):
        if path.is_file():
            assert not any(i in path.read_text(errors="ignore") for i in other_ids), path
    # The judged build: inputs hold the institution and exactly this slot's profiles; no detector anywhere.
    (world_dir,) = sorted((tmp_path / "run" / "attempt_1" / "build").glob("**/out/world"))
    inputs = world_dir.parents[1] / "inputs"
    assert sorted(p.name for p in inputs.iterdir()) == ["institution.json", "profiles.json"]
    assert json.loads((inputs / "profiles.json").read_text()) == [dict(p) for p in mine.profiles]
    sandbox_root = world_dir.parents[2]
    assert not [p for p in sandbox_root.rglob("*") if p.suffix in (".sql",) or "detector" in p.name]
    assert not any(i in p.read_text(errors="ignore") for p in sandbox_root.rglob("*.json") for i in other_ids)
    # Replaying the frozen script with the same profiles gives identical rows; reuse of an index fails.
    replay = run_build(outcome.script, tmp_path / "replay", institution=Profile.default(), profiles=mine.profiles)
    assert replay.ok, replay.error
    for table in ("customers", "accounts", "transactions"):
        assert ((replay.world_dir / "observable" / f"{table}.csv").read_bytes()
                == (world_dir / "observable" / f"{table}.csv").read_bytes())
    unpinned = run_build(outcome.script, tmp_path / "unpinned", institution=Profile.default())
    assert not unpinned.ok and "no slot profiles are pinned" in unpinned.error


# ----------------------------------------------------------------------- end to end
def _cards_root(tmp_path: Path) -> Path:
    root = tmp_path / "cards"
    for flag in (STRUCT, FUNNEL):
        shutil.copytree(REPO / "cards" / flag, root / flag)
    return root


def _approved(cards_root: Path, flags) -> list[ApprovedDetector]:
    return [ApprovedDetector.from_files(load_card(cards_root / f), cards_root / f / "detector.sql") for f in flags]


def segment_planner(spec, approved, institution, work_dir, *, segments=(), left_out=None):
    """The real allocator (no feasibility probe): settings a 3-deposit burst can't build are narrowed."""
    profiles = {d.flag_id: FlagProfile(d.card, SHAPES[d.flag_id]) for d in approved if d.flag_id in spec.flag_ids}
    allocation = allocate(spec, profiles, institution, segments=segments, left_out=left_out or {})
    slots = []
    for slot in allocation.slots:
        flags = []
        for f in slot.flags:
            if f.flag_id == STRUCT:
                n = f.settings["n_deposits"]
                f = dataclasses.replace(f, settings={**f.settings, "n_accounts": min(f.settings["n_accounts"], n),
                                                     "n_branches": min(f.settings["n_branches"], n)})
            flags.append(f)
        slots.append(dataclasses.replace(slot, flags=tuple(flags)))
    return Allocation(tuple(slots), allocation.relaxations)


def _segment_spec(run_id: str, flags, **overrides) -> RunSpec:
    values = {"run_id": run_id, "flag_ids": tuple(flags), "n_episodes": 2, "k": 1, "min_multi": 0,
              "period_start": date(2024, 7, 1), "period_end": date(2025, 6, 30), "seed": 77, "background_size": 6}
    values.update(overrides)
    return RunSpec(**values)


def _segment_run(tmp: Path, run_id: str, flags, approved_flags=None):
    root = tmp / "cards"
    if not root.exists():
        _cards_root(tmp)
    approved = _approved(root, approved_flags or flags)
    return run_stage_b(_segment_spec(run_id, flags), approved, ProfiledAuthor(), tmp / run_id,
                       institution=Profile.default(), planner=segment_planner, segments=SEGMENTS)


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    if sandbox_mode() != "seatbelt" or not seatbelt_available():
        pytest.skip("needs the macOS Seatbelt sandbox")
    tmp = tmp_path_factory.mktemp("segments")
    plain = _segment_run(tmp, "run-a", (STRUCT,))
    extra = _segment_run(tmp, "run-b", (STRUCT, FUNNEL))
    return plain, extra


def _background_rows(result) -> dict[str, list[str]]:
    """Every observable row of the run's background customers, from the bundle."""
    background = {c["customer_id"] for c in read_tables(result.run_dir / "background" / "observable")["customers"]}
    tables = {t: (result.bundle_dir / "observable" / f"{t}.csv").read_text().splitlines() for t in
              ("customers", "accounts", "transactions")}
    accounts = {line.split(",")[0] for line in tables["accounts"][1:] if line.split(",")[1] in background}
    assert background and accounts
    return {
        "customers": [r for r in tables["customers"][1:] if r.split(",")[0] in background],
        "accounts": [r for r in tables["accounts"][1:] if r.split(",")[0] in accounts],
        "transactions": [r for r in tables["transactions"][1:] if r.split(",")[1] in accounts],
    }


@seatbelt_only
def test_flags_do_not_change_ordinary_customers(two_runs):
    plain, extra = two_runs
    assert plain.bundle_dir is not None and extra.bundle_dir is not None, (plain.problems, extra.problems)
    assert plain.status == COMPLETE, (plain.problems, [r.reasons for r in plain.records])
    assert [r.slot.flag_ids for r in extra.records] == [(STRUCT,), (FUNNEL,)]
    a, b = _background_rows(plain), _background_rows(extra)
    assert a == b
    assert len(a["customers"]) == 6 and a["transactions"]


@seatbelt_only
def test_true_profiles_reach_the_answer_key_only(two_runs):
    result, _ = two_runs
    bundle = result.bundle_dir
    profiles = json.loads((bundle / "answer" / "true_profiles.json").read_text())
    customers = {c["customer_id"] for c in read_tables(bundle / "observable")["customers"]}
    assert set(profiles) == customers  # episode and background customers alike
    secrets = {p["profile_id"] for p in profiles.values()}
    columns = {c for cols in COLUMNS.values() for c in cols}  # opening_balance is also an accounts column
    secrets |= {key for p in profiles.values() for key in p["facts"] if "_" in key and key not in columns}
    secrets |= {"profile_id", "template_version", "segment_id"}
    for folder in [bundle / "observable", *(bundle / "investigator").iterdir()]:
        for path in folder.iterdir():
            text = path.read_text()
            assert not [s for s in secrets if s in text], path
    manifest = json.loads((bundle / "manifest.json").read_text())
    assert manifest["segments"] == [{"segment_id": t.segment_id, "version": t.version, "sha256": t.sha256()}
                                    for t in SEGMENTS]
    assert manifest["generation_rules_version"] >= 1
    assert manifest["run_spec"]["segments"] == [SegmentRef(t.segment_id, t.version, t.sha256()).to_dict()
                                                for t in SEGMENTS]
    report = (bundle / "report.md").read_text()
    assert "Retail salaried (retail_salaried), version 1" in report
    assert "Small business (small_business), version 1" in report
    # Each script ships with the slot profiles it was built with.
    for record in result.accepted:
        pinned = json.loads((bundle / "scripts" / f"{record.episode_id}.profiles.json").read_text())
        assert pinned == [dict(p) for p in record.slot.profiles]


@seatbelt_only
def test_a_resume_with_other_segments_is_refused(two_runs, tmp_path):
    plain, _ = two_runs
    approved = _approved(plain.run_dir.parent / "cards", [STRUCT])
    changed = dataclasses.replace(RETAIL, version=2, description="Personal customers paid a salary")
    with pytest.raises(RunError, match="different run spec|different set of segment templates"):
        run_stage_b(_segment_spec("run-a", (STRUCT,)), approved, ProfiledAuthor(), plain.run_dir,
                    institution=Profile.default(), planner=segment_planner, segments=(changed, BUSINESS))
    with pytest.raises(RunError, match="differ from the ones this run names"):
        run_stage_b(_segment_spec("run-a", (STRUCT,), segments=plain_refs()), approved, ProfiledAuthor(),
                    plain.run_dir, institution=Profile.default(), planner=segment_planner,
                    segments=(changed, BUSINESS))
    with pytest.raises(RunError, match="their templates were not given"):
        run_stage_b(_segment_spec("run-a", (STRUCT,), segments=plain_refs()), approved, ProfiledAuthor(),
                    plain.run_dir, institution=Profile.default(), planner=segment_planner)


def plain_refs() -> tuple[SegmentRef, ...]:
    return tuple(SegmentRef(t.segment_id, t.version, t.sha256()) for t in SEGMENTS)


def test_segments_json_pins_the_templates_and_a_changed_one_is_refused(tmp_path):
    """A resume whose templates hash differently is refused (the spec names the same ids and versions)."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    spec = _segment_spec("run-x", (STRUCT,))
    pipeline._pin(run_dir / "segments.json", [pipeline.segment_record(t) for t in SEGMENTS], "set of segment templates")
    changed = dataclasses.replace(RETAIL, description="Personal customers paid a salary")
    assert changed.sha256() != RETAIL.sha256() and changed.version == RETAIL.version
    with pytest.raises(RunError, match="different set of segment templates"):
        pipeline._pin(run_dir / "segments.json", [pipeline.segment_record(t) for t in (changed, BUSINESS)],
                      "set of segment templates")
    assert spec.segments == ()


def test_a_flag_fitting_no_segment_is_refused_before_anything_is_pinned(tmp_path):
    root = _cards_root(tmp_path)
    approved = _approved(root, [STRUCT, FUNNEL])
    with pytest.raises(RunError, match="Funnel account fits none of this run's segments"):
        run_stage_b(_segment_spec("run-y", (STRUCT, FUNNEL)), approved, ProfiledAuthor(), tmp_path / "run",
                    institution=Profile.default(), planner=segment_planner, segments=(BUSINESS,))
    assert not (tmp_path / "run").exists()


def test_the_left_out_choice_is_pinned_and_a_resume_cant_change_it(tmp_path):
    root = _cards_root(tmp_path)
    approved = _approved(root, [STRUCT])
    planned = []

    def stop(spec, approved, institution, work_dir, *, segments=(), left_out=None):
        planned.append(left_out)
        raise AllocationError("stopped after the pins (test)")

    run_dir = tmp_path / "run"
    kwargs = {"institution": Profile.default(), "planner": stop, "segments": SEGMENTS}
    with pytest.raises(AllocationError):
        run_stage_b(_segment_spec("run-z", (STRUCT,)), approved, ProfiledAuthor(), run_dir,
                    left_out={STRUCT: ["small_business", "small_business"], FUNNEL: []}, **kwargs)
    assert json.loads((run_dir / "left_out.json").read_text()) == {STRUCT: ["small_business"]}
    assert planned == [{STRUCT: ["small_business"]}]
    with pytest.raises(RunError, match="different choice of segments to leave red flags out of"):
        run_stage_b(_segment_spec("run-z", (STRUCT,)), approved, ProfiledAuthor(), run_dir, **kwargs)
    with pytest.raises(AllocationError):  # the same choice resumes
        run_stage_b(_segment_spec("run-z", (STRUCT,)), approved, ProfiledAuthor(), run_dir,
                    left_out={STRUCT: ["small_business"]}, **kwargs)


def test_the_generation_rules_version_is_pinned_and_a_resume_under_another_is_refused(tmp_path, monkeypatch):
    from redflag_sim.segments import activity

    root = _cards_root(tmp_path)
    approved = _approved(root, [STRUCT])

    def stop(spec, approved, institution, work_dir, *, segments=(), left_out=None):
        raise AllocationError("stopped after the pins (test)")

    run_dir = tmp_path / "run"
    kwargs = {"institution": Profile.default(), "planner": stop, "segments": SEGMENTS}
    with pytest.raises(AllocationError):
        run_stage_b(_segment_spec("run-r", (STRUCT,)), approved, ProfiledAuthor(), run_dir, **kwargs)
    pinned = json.loads((run_dir / "generation_rules.json").read_text())
    assert pinned == {"generation_rules_version": activity.GENERATION_RULES_VERSION}
    monkeypatch.setattr(activity, "GENERATION_RULES_VERSION", activity.GENERATION_RULES_VERSION + 1)
    with pytest.raises(RunError, match="different version of the rules that generate ordinary activity"):
        run_stage_b(_segment_spec("run-r", (STRUCT,)), approved, ProfiledAuthor(), run_dir, **kwargs)
    monkeypatch.undo()
    with pytest.raises(AllocationError):  # the same version resumes
        run_stage_b(_segment_spec("run-r", (STRUCT,)), approved, ProfiledAuthor(), run_dir, **kwargs)


@seatbelt_only
def test_a_run_without_segments_still_works_and_resumes(tmp_path, monkeypatch):
    old = {"run_id": "run-old", "flag_ids": [STRUCT], "n_episodes": 1, "period_start": "2024-07-01",
           "period_end": "2025-06-30", "seed": 77, "k": None, "max_flags": 2, "min_multi": 2,
           "background_size": 6, "history_months": 6}
    spec = RunSpec.from_dict(old)
    assert spec.segments == () and spec.to_dict() == old
    old_slot = {"index": 0, "slot_id": "slot_000", "arrangement": "single", "timing": "single",
                "history_start": "2024-07-01", "seed": 3333, "branch_seed": 2222, "min_gap_days": 0,
                "period_end": "2025-06-30",
                "flags": [{"flag_id": STRUCT, "window_start": "2025-03-03", "window_end": "2025-03-09",
                           "settings": {"n_deposits": 4, "window_days": 4, "deposit_amount": 9000,
                                        "n_accounts": 2, "n_branches": 2}, "strata": {}}]}
    slot = Slot.from_dict(old_slot)
    assert slot.segment_id is None and slot.profiles == () and slot.to_dict() == old_slot
    used = []
    real = pipeline.build_background

    def spy(*args, provider=None, **kwargs):
        used.append(provider)
        return real(*args, provider=provider, **kwargs)

    monkeypatch.setattr(pipeline, "build_background", spy)

    class OldAuthor:
        def run(self, *, system_prompt, message, workspace, tools):
            (workspace / "episode.py").write_text((FIXTURES / "structuring_episode.py").read_text())
            return "done"

    root = _cards_root(tmp_path)
    approved = _approved(root, [STRUCT])
    run_dir = tmp_path / "run"
    result = run_stage_b(spec, approved, OldAuthor(), run_dir, institution=Profile.default(),
                         planner=lambda *a: Allocation((slot,)))
    assert result.status == COMPLETE, (result.problems, [r.reasons for r in result.records])
    assert used == [None]  # build_background's default provider: DefaultBackground(varied=True)
    assert json.loads((run_dir / "spec.json").read_text()) == old
    assert not (run_dir / "segments.json").exists()
    manifest = json.loads((result.bundle_dir / "manifest.json").read_text())
    assert "segments" not in manifest and "generation_rules_version" not in manifest
    assert not (result.bundle_dir / "answer" / "true_profiles.json").exists()
    assert not list((result.bundle_dir / "scripts").glob("*.profiles.json"))
    assert "## Segments" not in (result.bundle_dir / "report.md").read_text()

    class NoCalls:
        def run(self, **kwargs):
            raise AssertionError("a finished slot was generated again")

    resumed = run_stage_b(spec, approved, NoCalls(), run_dir, institution=Profile.default(),
                          planner=lambda *a: Allocation((slot,)))
    assert resumed.status == COMPLETE
