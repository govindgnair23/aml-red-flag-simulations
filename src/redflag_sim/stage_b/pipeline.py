"""``run_stage_b``: a run spec to a finished bundle, resumable per slot.

The order is:

1. **Guard:** every targeted card must be approved (``approved`` comes from
   ``app.service.list_approved_cards``); cards the institution can't run are left out and
   reported "not available at this institution". The institution profile is resolved once
   and used for every build in the run.
2. **Plan:** flag profiles, the allocator and the feasibility probe (``plan_run``).
3. **Slots**, in order. Each finished slot is persisted (``slots/<slot_id>/outcome.json``),
   so a rerun of the same run directory skips it.
4. **Background**, **combine**, **cuts** and the **final check** (``combine.py``).
5. **Card hashes re-checked**, then the **bundle** and ``report.md``.

Failed and quarantined slots leave the run short; the report says by how many and why.
A final-check problem or a card that changed during the run fails the run: the report is
written, the bundle is not.

State has one writer: this function. ``run.json`` is written last.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from redflag_sim.institution_cards import unrunnable
from redflag_sim.institution_runtime import active_profile
from redflag_sim.seeding import derive_effective_seed
from redflag_sim.stage_a.backends import AuthorBackend
from redflag_sim.stage_b import bundle, report
from redflag_sim.stage_b.accept import ApprovedDetector, cards_needing_review
from redflag_sim.stage_b.allocate import allocate
from redflag_sim.stage_b.background import BackgroundProvider, build_background
from redflag_sim.stage_b.combine import (
    BACKGROUND,
    CheckResult,
    Combined,
    CombineError,
    Expected,
    Source,
    background_sample,
    combine,
    cut,
    final_check,
)
from redflag_sim.stage_b.feasibility import (
    PositiveProbe,
    flag_profile,
    probe_allocation,
)
from redflag_sim.stage_b.generator import SlotOutcome, generate_episode
from redflag_sim.stage_b.spec import Allocation, Relaxation, RunSpec, Slot
from redflag_sim.world.institution import Profile

POSITIVE = Path("examples") / "positive.py"
COMPLETE, SHORT, FAILED = "complete", "short", "failed"

Planner = Callable[[RunSpec, Sequence[ApprovedDetector], Profile, Path], Allocation]
Generator = Callable[..., SlotOutcome]


class RunError(RuntimeError):
    """The run can't start or resume: a card isn't approved, or the run directory belongs to another run."""


def _sha256(path: Path) -> str:
    from redflag_sim.app.evidence_pack import sha256_file

    return sha256_file(path)


def episode_id(slot: Slot) -> str:
    return f"episode_{slot.index + 1:03d}"


def card_dir(det: ApprovedDetector) -> Path:
    return det.detector.parent


def card_record(det: ApprovedDetector) -> dict[str, Any]:
    """The card as it is on disk now: version, detector hash (from the file) and card file hash."""
    return {"flag_id": det.flag_id, "version": det.version, "detector_sha256": _sha256(det.detector),
            "card_sha256": _sha256(card_dir(det) / "card.yaml")}


# ----------------------------------------------------------------------------- guard
def guard(spec: RunSpec, approved: Sequence[ApprovedDetector], institution: Profile) -> tuple[RunSpec, list[Relaxation]]:
    """The spec narrowed to the cards this institution can run, and the cards left out."""
    by_id = {d.flag_id: d for d in approved}
    missing = [f for f in spec.flag_ids if f not in by_id]
    if missing:
        raise RunError(f"not approved (or changed since approval): {', '.join(missing)}")
    left_out = []
    keep = []
    for flag_id in spec.flag_ids:
        reasons = unrunnable(by_id[flag_id].card, institution)
        if reasons:
            left_out.append(Relaxation("not_available", f"{flag_id}: not available at this institution. "
                                       + " ".join(reasons), flag_id))
        else:
            keep.append(flag_id)
    if not keep:
        raise RunError("none of the targeted red flags can run at this institution: "
                       + "; ".join(r.detail for r in left_out))
    return (replace(spec, flag_ids=tuple(keep)) if left_out else spec), left_out


def plan_run(spec: RunSpec, approved: Sequence[ApprovedDetector], institution: Profile, work_dir: Path) -> Allocation:
    """Flag profiles, the allocation and the feasibility probe; no model calls."""
    by_id = {d.flag_id: d for d in approved}
    cards = {f: by_id[f].card for f in spec.flag_ids}
    positives = {f: card_dir(by_id[f]) / POSITIVE for f in spec.flag_ids}
    profiles = {f: flag_profile(cards[f], positives[f], work_dir / "profiles", institution) for f in spec.flag_ids}
    allocation = allocate(spec, profiles, institution)
    probe = PositiveProbe(cards, positives, work_dir / "probe",
                          detectors={d.flag_id: d.detector for d in approved}, institution=institution)
    return probe_allocation(spec, profiles, allocation, probe, institution=institution)


# ----------------------------------------------------------------------- slot records
@dataclass(frozen=True)
class SlotRecord:
    """A finished slot, as persisted in ``slots/<slot_id>/outcome.json``."""

    slot: Slot
    status: str
    attempts: int
    labels: tuple[dict[str, Any], ...] = ()
    masked: tuple[dict[str, Any], ...] = ()
    reasons: tuple[str, ...] = ()
    quarantined_flags: tuple[str, ...] = ()
    detector_errors: tuple[str, ...] = ()
    #: Relative to the slot directory, for accepted slots: the frozen script and its world.
    script: str | None = None
    world: str | None = None

    @property
    def accepted(self) -> bool:
        return self.script is not None and self.world is not None

    @property
    def episode_id(self) -> str:
        return episode_id(self.slot)

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["slot"] = self.slot.to_dict()
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SlotRecord:
        values = dict(data)
        values["slot"] = Slot.from_dict(data["slot"])
        for key in ("labels", "masked", "reasons", "quarantined_flags", "detector_errors"):
            values[key] = tuple(values.get(key) or ())
        return cls(**values)


def _built_world(attempt_dir: Path) -> Path:
    found = sorted((attempt_dir / "build").glob("**/out/world"))
    if not found:
        raise RuntimeError(f"no exported world under {attempt_dir}")
    return found[0]


def record_outcome(outcome: SlotOutcome, slot_dir: Path) -> SlotRecord:
    """Persist one slot's outcome; for an accepted slot, keep its script and world next to it."""
    result = outcome.result
    script = world = None
    if outcome.accepted and outcome.script is not None and result is not None:
        attempt = int(result.record.get("attempt", len(outcome.attempts)))
        target = slot_dir / "world"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(_built_world(slot_dir / f"attempt_{attempt}"), target)
        script, world = outcome.script.relative_to(slot_dir).as_posix(), "world"
    record = SlotRecord(
        slot=outcome.slot,
        status=outcome.status,
        attempts=len(outcome.attempts),
        labels=tuple(asdict(label) for label in (result.labels if result else ())),
        masked=tuple(asdict(m) for m in (result.masked if result else ())),
        reasons=tuple(outcome.reasons),
        quarantined_flags=tuple(result.quarantined_flags if result else ()),
        detector_errors=tuple(result.detector_errors if result else ()),
        script=script,
        world=world,
    )
    (slot_dir / "outcome.json").write_text(json.dumps(record.to_dict(), indent=2, sort_keys=True), encoding="utf-8")
    return record


# ------------------------------------------------------------------------------- run
@dataclass(frozen=True)
class RunResult:
    run_dir: Path
    status: str
    records: tuple[SlotRecord, ...]
    bundle_dir: Path | None = None
    problems: tuple[str, ...] = ()
    relaxations: tuple[Relaxation, ...] = ()
    checks: tuple[CheckResult, ...] = field(default_factory=tuple)

    @property
    def accepted(self) -> list[SlotRecord]:
        return [r for r in self.records if r.accepted]


def _pin(path: Path, value: Any, what: str) -> None:
    """Write ``value`` on the first run; on a rerun, refuse if it changed."""
    text = json.dumps(value, indent=2, sort_keys=True)
    if path.is_file():
        if path.read_text(encoding="utf-8") != text:
            raise RunError(f"this run directory was started with a different {what}; start a new run instead")
        return
    path.write_text(text, encoding="utf-8")


def _load_allocation(path: Path, make: Callable[[], Allocation]) -> Allocation:
    if path.is_file():
        return Allocation.from_dict(json.loads(path.read_text(encoding="utf-8")))
    allocation = make()
    path.write_text(json.dumps(allocation.to_dict(), indent=2, sort_keys=True), encoding="utf-8")
    return allocation


def run_stage_b(
    spec: RunSpec,
    approved: Sequence[ApprovedDetector],
    author: AuthorBackend,
    run_dir: Path,
    *,
    institution: Profile | None = None,
    planner: Planner = plan_run,
    generate: Generator = generate_episode,
    background: BackgroundProvider | None = None,
    workspaces: Path | None = None,
    model: str = "",
    backend: str = "",
    on_progress: Callable[[str], None] | None = None,
) -> RunResult:
    """Take ``spec`` to a bundle under ``run_dir/bundle`` (resumable: finished slots are kept)."""
    progress = on_progress or (lambda _msg: None)
    profile = institution if institution is not None else active_profile()
    run_dir.mkdir(parents=True, exist_ok=True)
    _pin(run_dir / "spec.json", spec.to_dict(), "run spec")
    _pin(run_dir / "institution.json", {"version": profile.version, "sha256": profile.sha256()}, "institution profile")
    narrowed, left_out = guard(spec, approved, profile)
    cards_at_start = [card_record(d) for d in approved]
    stale = [c["flag_id"] for c, d in zip(cards_at_start, approved, strict=True) if c["detector_sha256"] != d.sha256]
    if stale:
        raise RunError(f"changed since approval: {', '.join(stale)}")
    _pin(run_dir / "cards.json", cards_at_start, "set of approved cards")

    progress("Planning the episodes")
    allocation = _load_allocation(run_dir / "allocation.json",
                                  lambda: planner(narrowed, approved, profile, run_dir / "plan"))
    relaxations = (*left_out, *allocation.relaxations)
    workspaces = workspaces or run_dir / "workspaces"
    records: list[SlotRecord] = []
    for slot in allocation.slots:
        slot_dir = run_dir / "slots" / slot.slot_id
        done = slot_dir / "outcome.json"
        if done.is_file():
            records.append(SlotRecord.from_dict(json.loads(done.read_text(encoding="utf-8"))))
            continue
        progress(f"Writing episode {slot.index + 1} of {len(allocation.slots)}")
        if slot_dir.exists():
            shutil.rmtree(slot_dir)  # an unfinished slot starts over
        workspace = workspaces / slot.slot_id
        if workspace.exists():
            shutil.rmtree(workspace)
        outcome = generate(slot, approved, workspace, author, run_dir=slot_dir, institution=profile)
        records.append(record_outcome(outcome, slot_dir))

    accepted = [r for r in records if r.accepted]
    problems: list[str] = []
    checks: list[CheckResult] = []
    combined: Combined | None = None
    cuts: dict[str, Path] = {}
    branch_seed = allocation.slots[0].branch_seed if allocation.slots else 0
    background_seed = derive_effective_seed(spec.seed, {"purpose": "background"}, spec.run_id, 0)
    if accepted:
        progress("Adding background customers and combining")
        bg_dir = build_background(run_dir / "background", seed=background_seed, size=spec.background_size,
                                  start=spec.period_start, end=spec.period_end, institution=profile,
                                  branch_seed=branch_seed, provider=background)
        sources = [Source(r.episode_id, run_dir / "slots" / r.slot.slot_id / r.world) for r in accepted]
        sources.append(Source(BACKGROUND, bg_dir))
        try:
            combined = combine(sources, run_dir / "combined", tags=[d.flag_id for d in approved])
        except CombineError as exc:
            problems.append(f"The episodes could not be combined: {exc}")
        if combined is not None:
            pool = combined.customers_of(BACKGROUND)
            for r in accepted:
                seed = derive_effective_seed(spec.seed, {"purpose": "cut"}, spec.run_id, r.slot.index)
                keep = combined.customers_of(r.episode_id) + background_sample(pool, seed)
                cuts[r.episode_id] = cut(combined, keep, run_dir / "cuts" / r.episode_id)
            progress("Re-checking every red flag on the combined data")
            expected = [Expected(r.episode_id, {lab["flag_id"]: tuple(lab["evidence_txn_ids"]) for lab in r.labels},
                                 tuple(m["flag_id"] for m in r.masked)) for r in accepted]
            checks = final_check(combined, cuts, approved, expected, run_dir / "check")
            problems += [p for c in checks for p in c.problems]
    else:
        problems.append("No episode was accepted.")

    changed = [c["flag_id"] for c, now in zip(cards_at_start, (card_record(d) for d in approved), strict=True)
               if c != now]
    if changed:
        problems.append(f"These cards changed during the run: {', '.join(changed)}. Approve them again and "
                        "start a new run.")

    status = FAILED if problems else (COMPLETE if len(accepted) == len(allocation.slots) else SHORT)
    review = cards_needing_review(
        [(r.slot.index, f) for r in records for f in (*r.quarantined_flags, *r.detector_errors)])
    manifest = bundle.manifest(spec, approved, profile, status=status, model=model, backend=backend,
                               branch_seed=branch_seed, background_seed=background_seed)
    bundle_dir = None
    if status != FAILED and combined is not None:
        progress("Writing the bundle")
        bundle_dir = bundle.write_bundle(run_dir / "bundle", run_dir=run_dir, manifest=manifest, combined=combined,
                                         cuts=cuts, records=accepted, approved=approved, profile=profile,
                                         seed=spec.seed)
    text = report.render(spec, allocation, records, relaxations=relaxations, checks=checks, problems=problems,
                         status=status, review=review, profile=profile, combined=combined,
                         background_size=spec.background_size)
    (bundle_dir or run_dir).joinpath("report.md").write_text(text, encoding="utf-8")
    run_record = {"status": status, "accepted": len(accepted), "slots": len(allocation.slots),
                  "problems": problems, "bundle": "bundle" if bundle_dir else None,
                  "institution": {"version": profile.version, "sha256": profile.sha256()},
                  "finished": datetime.now(UTC).isoformat(timespec="seconds")}
    (run_dir / "run.json").write_text(json.dumps(run_record, indent=2, sort_keys=True), encoding="utf-8")
    return RunResult(run_dir, status, tuple(records), bundle_dir, tuple(problems), tuple(relaxations), tuple(checks))
