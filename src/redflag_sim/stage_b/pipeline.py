"""``run_stage_b``: a run spec to a finished bundle, resumable per slot.

The order is:

1. **Guard:** every targeted card must be approved (``approved`` comes from
   ``app.service.list_approved_cards``); cards the institution can't run are left out and
   reported "not available at this institution". The institution profile is resolved once
   and used for every build in the run.
2. **Plan:** flag profiles, the allocator and the feasibility probe (``plan_run``). With
   segments, the allocator gives each slot a segment its flags fit and true profiles drawn
   from it, and the background comes from the segments (``SegmentBackground``).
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
import os
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from redflag_sim.institution_cards import unrunnable
from redflag_sim.institution_runtime import active_profile
from redflag_sim.seeding import derive_effective_seed
from redflag_sim.segments import activity
from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.stage_a.backends import AuthorBackend
from redflag_sim.stage_b import bundle, report
from redflag_sim.stage_b.accept import ApprovedDetector, cards_needing_review
from redflag_sim.stage_b.allocate import AllocationError, allocate, eligible_segments
from redflag_sim.stage_b.background import BackgroundProvider, build_background
from redflag_sim.stage_b.background_segments import SegmentBackground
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
from redflag_sim.stage_b.spec import (
    Allocation,
    Relaxation,
    RunSpec,
    SegmentRef,
    Slot,
    shared_seed,
)
from redflag_sim.world.institution import Profile

POSITIVE = Path("examples") / "positive.py"
COMPLETE, SHORT, FAILED = "complete", "short", "failed"

#: ``planner(spec, approved, institution, work_dir)``; runs with segments also pass ``segments=``
#: (the templates) and ``left_out=`` (flag id -> segment ids the user left it out of).
Planner = Callable[..., Allocation]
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
def guard(
    spec: RunSpec,
    approved: Sequence[ApprovedDetector],
    institution: Profile,
    unavailable: Mapping[str, Sequence[str]] | None = None,
) -> tuple[RunSpec, list[Relaxation]]:
    """The spec narrowed to the cards this institution can run, and the cards left out.

    ``unavailable``: approved cards the institution can't run, with reasons
    (``Service.unrunnable_cards``); ``list_approved_cards`` leaves them out of ``approved``.
    """
    unavailable = unavailable or {}
    by_id = {d.flag_id: d for d in approved}
    missing = [f for f in spec.flag_ids if f not in by_id and f not in unavailable]
    if missing:
        raise RunError(f"not approved (or changed since approval): {', '.join(missing)}")
    left_out = []
    keep = []
    for flag_id in spec.flag_ids:
        reasons = list(unavailable[flag_id]) if flag_id in unavailable else unrunnable(by_id[flag_id].card, institution)
        if reasons:
            left_out.append(Relaxation("not_available", f"{flag_id}: not available at this institution. "
                                       + " ".join(reasons), flag_id))
        else:
            keep.append(flag_id)
    if not keep:
        raise RunError("none of the targeted red flags can run at this institution: "
                       + "; ".join(r.detail for r in left_out))
    return (replace(spec, flag_ids=tuple(keep)) if left_out else spec), left_out


def plan_run(
    spec: RunSpec,
    approved: Sequence[ApprovedDetector],
    institution: Profile,
    work_dir: Path,
    *,
    segments: Sequence[SegmentTemplate] = (),
    left_out: Mapping[str, Sequence[str]] | None = None,
) -> Allocation:
    """Flag profiles, the allocation and the feasibility probe; no model calls."""
    by_id = {d.flag_id: d for d in approved}
    cards = {f: by_id[f].card for f in spec.flag_ids}
    positives = {f: card_dir(by_id[f]) / POSITIVE for f in spec.flag_ids}
    profiles = {f: flag_profile(cards[f], positives[f], work_dir / "profiles", institution) for f in spec.flag_ids}
    allocation = allocate(spec, profiles, institution, segments=segments, left_out=left_out or {})
    probe = PositiveProbe(cards, positives, work_dir / "probe",
                          detectors={d.flag_id: d.detector for d in approved}, institution=institution)
    return probe_allocation(spec, profiles, allocation, probe, institution=institution,
                            segments={t.segment_id: t for t in segments})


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


def write_json(path: Path, value: Any) -> None:
    """Write JSON atomically (temp file, then rename), so a kill mid-write can't leave a partial file."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _built_world(attempt_dir: Path) -> Path:
    found = sorted((attempt_dir / "build").glob("**/out/world"))
    if not found:
        raise RuntimeError(f"no exported world under {attempt_dir}")
    return found[0]


def record_outcome(outcome: SlotOutcome, slot_dir: Path) -> SlotRecord:
    """Persist one slot's outcome; for an accepted slot, keep its script and world next to it."""
    result = outcome.result
    script = world = None
    slot_dir.mkdir(parents=True, exist_ok=True)  # a slot whose every attempt wrote no script made no attempt dir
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
    write_json(slot_dir / "outcome.json", record.to_dict())
    return record


def _changed(at_start: Sequence[dict[str, Any]], approved: Sequence[ApprovedDetector]) -> list[str]:
    return [c["flag_id"] for c, d in zip(at_start, approved, strict=True) if c != card_record(d)]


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
    write_json(path, value)


def segment_record(template: SegmentTemplate) -> dict[str, Any]:
    """What a run pins of a segment template: its id, version, content hash and content."""
    return {**SegmentRef(template.segment_id, template.version, template.sha256()).to_dict(),
            "template": template.to_dict()}


def left_out_record(left_out: Mapping[str, Sequence[str]] | None) -> dict[str, list[str]]:
    """``left_out`` in one canonical form (sorted, no empty entries), as a run pins it."""
    return {flag: sorted(set(ids)) for flag, ids in sorted((left_out or {}).items()) if ids}


def _segments_for(spec: RunSpec, segments: Sequence[SegmentTemplate]) -> tuple[RunSpec, tuple[SegmentTemplate, ...]]:
    """The spec naming exactly the given templates (sorted by id); refuses a mismatch.

    A spec without segments takes the templates' refs; a spec with segments must match them.
    """
    templates = tuple(sorted(segments, key=lambda t: t.segment_id))
    refs = tuple(SegmentRef(t.segment_id, t.version, t.sha256()) for t in templates)
    if not templates:
        if spec.segments:
            raise RunError("this run names segments ("
                           + ", ".join(f"{r.segment_id} v{r.version}" for r in spec.segments)
                           + ") but their templates were not given")
        return spec, ()
    if spec.segments and tuple(sorted(spec.segments, key=lambda r: r.segment_id)) != refs:
        raise RunError("the segment templates given differ from the ones this run names; start a new run instead")
    return (spec if spec.segments else replace(spec, segments=refs)), templates


def _load_allocation(path: Path, make: Callable[[], Allocation]) -> Allocation:
    if path.is_file():
        return Allocation.from_dict(json.loads(path.read_text(encoding="utf-8")))
    allocation = make()
    write_json(path, allocation.to_dict())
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
    unavailable: Mapping[str, Sequence[str]] | None = None,
    segments: Sequence[SegmentTemplate] = (),
    left_out: Mapping[str, Sequence[str]] | None = None,
) -> RunResult:
    """Take ``spec`` to a bundle under ``run_dir/bundle`` (resumable: finished slots are kept).

    ``segments``: the approved segment templates ordinary and episode customers come from
    (pinned in ``segments.json``; a resume with other templates is refused). Without them the
    run uses the default background, as before. ``left_out``: per flag, segments the user chose
    not to place it in (pinned in ``left_out.json`` with the segments; a resume with another
    choice is refused).
    """
    progress = on_progress or (lambda _msg: None)
    profile = institution if institution is not None else active_profile()
    spec, templates = _segments_for(spec, segments)
    narrowed, unrunnable_left_out = guard(spec, approved, profile, unavailable)
    cards_at_start = [card_record(d) for d in approved]
    stale = [c["flag_id"] for c, d in zip(cards_at_start, approved, strict=True) if c["detector_sha256"] != d.sha256]
    if stale:
        raise RunError(f"changed since approval: {', '.join(stale)}")
    if templates:  # a flag that fits none of the segments is refused before anything is pinned
        by_id = {d.flag_id: d.card for d in approved}
        try:
            eligible_segments(narrowed.flag_ids, by_id, templates, left_out or {})
        except AllocationError as exc:
            raise RunError(str(exc)) from None
    # Pinned only once the guard has passed, so a refused start leaves nothing behind.
    run_dir.mkdir(parents=True, exist_ok=True)
    _pin(run_dir / "spec.json", spec.to_dict(), "run spec")
    _pin(run_dir / "institution.json", {"version": profile.version, "sha256": profile.sha256()}, "institution profile")
    _pin(run_dir / "cards.json", cards_at_start, "set of approved cards")
    left = left_out_record(left_out)
    if templates:  # only runs with segments: older run directories keep their files
        _pin(run_dir / "segments.json", [segment_record(t) for t in templates], "set of segment templates")
        # The user's "No" answers (R92a) are part of the run: a resume can't change them.
        _pin(run_dir / "left_out.json", left, "choice of segments to leave red flags out of")
        # Ordinary activity comes from code: a resume after that code changed would mix two generations.
        _pin(run_dir / "generation_rules.json", {"generation_rules_version": activity.GENERATION_RULES_VERSION},
             "version of the rules that generate ordinary activity (this app was updated since the run started)")

    progress("Planning the episodes")
    plan_options: dict[str, Any] = {"segments": templates, "left_out": left} if templates else {}
    allocation = _load_allocation(run_dir / "allocation.json",
                                  lambda: planner(narrowed, approved, profile, run_dir / "plan", **plan_options))
    relaxations = (*unrunnable_left_out, *allocation.relaxations)
    if templates and background is None:
        background = SegmentBackground(templates)
    workspaces = workspaces or run_dir / "workspaces"
    records: list[SlotRecord] = []
    changed: list[str] = []
    for slot in allocation.slots:
        changed = _changed(cards_at_start, approved)
        if changed:
            break  # don't spend model calls on episodes a changed card would judge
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
    background_seed = shared_seed(spec, "background")
    if accepted and not changed:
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
    elif not changed:
        problems.append("No episode was accepted.")

    changed = changed or _changed(cards_at_start, approved)
    if changed:
        problems.append(f"These cards changed during the run: {', '.join(changed)}. Approve them again and "
                        "start a new run.")

    status = FAILED if problems else (COMPLETE if len(accepted) == len(allocation.slots) else SHORT)
    review = cards_needing_review(
        [(r.slot.index, f) for r in records for f in (*r.quarantined_flags, *r.detector_errors)])
    manifest = bundle.manifest(spec, approved, profile, status=status, model=model, backend=backend,
                               branch_seed=branch_seed, background_seed=background_seed, segments=templates)
    bundle_dir = None
    for stale_output in (run_dir / "bundle", run_dir / "report.md"):
        if stale_output.is_dir():
            shutil.rmtree(stale_output)
        elif stale_output.exists():
            stale_output.unlink()
    if status != FAILED and combined is not None:
        progress("Writing the bundle")
        bundle_dir = bundle.write_bundle(run_dir / "bundle", run_dir=run_dir, manifest=manifest, combined=combined,
                                         cuts=cuts, records=accepted, approved=approved, profile=profile,
                                         seed=spec.seed)
    text = report.render(spec, allocation, records, relaxations=relaxations, checks=checks, problems=problems,
                         status=status, review=review, profile=profile, combined=combined,
                         background_size=spec.background_size, segments=templates)
    (bundle_dir or run_dir).joinpath("report.md").write_text(text, encoding="utf-8")
    run_record = {"status": status, "accepted": len(accepted), "slots": len(allocation.slots),
                  "problems": problems, "bundle": "bundle" if bundle_dir else None,
                  "institution": {"version": profile.version, "sha256": profile.sha256()},
                  "finished": datetime.now(UTC).isoformat(timespec="seconds")}
    write_json(run_dir / "run.json", run_record)
    return RunResult(run_dir, status, tuple(records), bundle_dir, tuple(problems), tuple(relaxations), tuple(checks))
