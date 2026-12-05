"""Feasibility probe: check each slot's settings on the card's own frozen positive example.

Settings are stratified per dimension independently, so a combination can be
impossible (funnel ``n_states = 5`` with ``n_deposits = 4``). Before a slot is issued,
each flag's vector is built with the card's positive example (``build(settings)`` in
the sandbox), measured, compared with what was asked (``settings_mismatches``) and
judged by the card's oracle. No model and no detector is involved.

When the pipeline passes the other approved detectors, each is also run on the built
positive (the pipeline does this, never the generator). A detector whose hits cite only
the flag's own evidence means those settings make the slot *imply* another red flag
(funnel deposits that also look structured): the probe resamples to avoid it, and if no
vector avoids it the slot keeps an ``implied_co_occurrence`` relaxation; acceptance masks
that flag rather than asking the generator to repair it.

On failure the vector is resampled inside its strata, up to ``bound`` times; then each
dimension's full range is tried (an ``infeasible_stratum`` relaxation); then the
example's own defaults (``{}``, an ``infeasible_settings`` relaxation). If even the
defaults fail, the card's positive is broken and ``FeasibilityError`` is raised. In a slot
with a segment, a card with code-valued dimensions skips its defaults (they may post a type
the segment doesn't generate) and tries only the code values the segment supports; if none
builds, ``FeasibilityError`` is raised rather than building off-segment.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from redflag_sim.cards import Card
from redflag_sim.institution_cards import code_values, fallback_settings
from redflag_sim.institution_runtime import active_profile
from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.stage_a.oracle import expected_verdict
from redflag_sim.stage_b.allocate import (
    FlagProfile,
    resample_settings,
    segment_dimension,
    strata,
    usable_range,
)
from redflag_sim.stage_b.episode import measured, run_build, slot_mismatches
from redflag_sim.stage_b.spec import Allocation, Relaxation, RunSpec, SlotFlag
from redflag_sim.world.institution import Profile
from redflag_sim.world.measure import realized_settings

#: Resamples per slot flag inside its strata, and again over the full ranges.
DEFAULT_BOUND = 5


class FeasibilityError(RuntimeError):
    """A card's positive example cannot be built even with its own defaults."""


@dataclass(frozen=True)
class ProbeOutcome:
    ok: bool
    problems: tuple[str, ...] = ()
    #: Other approved cards whose detector fires on this flag's own evidence with these settings.
    implies: tuple[str, ...] = ()


Probe = Callable[[str, dict[str, Any]], ProbeOutcome]


def _key(flag_id: str, settings: Mapping[str, Any]) -> str:
    return json.dumps([flag_id, settings], sort_keys=True)


class PositiveProbe:
    """Builds the card's positive example with a settings vector and judges the result."""

    def __init__(
        self,
        cards: Mapping[str, Card],
        positives: Mapping[str, Path],
        work_dir: Path,
        detectors: Mapping[str, Path] | None = None,
        institution: Profile | None = None,
    ) -> None:
        self.cards = dict(cards)
        #: Every build in this probe uses one profile (resolved once).
        self.institution = institution if institution is not None else active_profile()
        self.positives = dict(positives)
        self.work_dir = work_dir
        #: Every approved detector by flag id (pipeline side only; never reaches a model).
        self.detectors = dict(detectors or {})
        self._cache: dict[str, ProbeOutcome] = {}

    def __call__(self, flag_id: str, settings: dict[str, Any]) -> ProbeOutcome:
        key = _key(flag_id, settings)
        if key in self._cache:
            return self._cache[key]
        card = self.cards[flag_id]
        run = run_build(self.positives[flag_id], self.work_dir / f"{flag_id}_{len(self._cache)}",
                        settings=settings, institution=self.institution)
        if not run.ok or run.world_dir is None:
            outcome = ProbeOutcome(False, (f"the positive example failed to build: {run.error}",))
        else:
            realized = realized_settings(measured(card), run.world_dir)
            problems = slot_mismatches(card, settings, realized)
            if settings and not run.meta.get("accepts_settings"):
                problems.insert(0, "the positive example does not take settings")
            verdict = expected_verdict(card, realized)
            if verdict.expected == "either":
                problems.append(f"inside an approximate threshold's margin ({', '.join(verdict.within_margin)})")
            elif verdict.expected != "fire":
                failing = ", ".join(verdict.failing) or ", ".join(verdict.undefined) or "undecided"
                problems.append(f"the card's conditions do not all hold ({failing})")
            implies = self._implies(flag_id, run.world_dir) if not problems else ()
            outcome = ProbeOutcome(not problems, tuple(problems), implies)
        self._cache[key] = outcome
        return outcome


    def _implies(self, flag_id: str, world_dir: Path) -> tuple[str, ...]:
        from redflag_sim.detect import run_detector
        from redflag_sim.stage_b.accept import implied
        from redflag_sim.world.measure import evidence_rows

        evidence = {r["txn_id"] for r in evidence_rows(world_dir)}
        out = []
        for other, detector in sorted(self.detectors.items()):
            if other == flag_id:
                continue
            result = run_detector(detector, world_dir / "observable", flag_id=other)
            if result.ok and any(implied(h.txn_ids, evidence) for h in result.hits):
                out.append(other)
        return tuple(out)


def flag_profile(card: Card, positive: Path, work_dir: Path, institution: Profile | None = None) -> FlagProfile:
    """The card's intervention shape (name, replaced rule), read from its positive's built world.

    The positive is built with its own defaults; when the institution forbids those (e.g. its
    default outflow channel is not offered), with each ``fallback_settings`` vector in turn.
    """
    profile = institution if institution is not None else active_profile()
    errors = []
    for i, settings in enumerate([None, *fallback_settings(card, profile)]):
        run = run_build(positive, work_dir / f"{card.id}_profile{'' if i == 0 else f'_{i}'}",
                        settings=settings, institution=profile)
        if run.ok:
            return FlagProfile(card, tuple((iv["name"], iv["replace"]) for iv in run.interventions))
        errors.append(run.error)
    raise FeasibilityError(f"{card.id}: the positive example failed to build: {errors[0]}")


def _full_strata(card: Card) -> dict[str, list[Any]]:
    return {d.name: list(strata(d, 1, usable_range(card, d))[0]) for d in card.variation_dimensions}


def probe_flag(
    spec: RunSpec, card: Card, flag: SlotFlag, slot_index: int, probe: Probe, bound: int = DEFAULT_BOUND,
    institution: Profile | None = None, template: SegmentTemplate | None = None,
) -> tuple[SlotFlag, list[Relaxation]]:
    """A feasible version of ``flag`` and any relaxation it needed.

    In its strata, a vector that implies no other approved red flag is preferred; when every
    feasible one does, the first is kept with an ``implied_co_occurrence`` relaxation.
    ``template``: the slot's segment, which resampled settings stay inside.
    """
    fallback: tuple[dict[str, Any], tuple[str, ...]] | None = None
    candidates = [flag.settings] + [resample_settings(spec, card, flag, slot_index, a, institution=institution,
                                                      template=template) for a in range(1, bound + 1)]
    for settings in candidates:
        outcome = probe(flag.flag_id, settings)
        if outcome.ok and not outcome.implies:
            return (flag if settings is flag.settings else replace(flag, settings=settings)), []
        if outcome.ok and fallback is None:
            fallback = (settings, outcome.implies)
    if fallback is not None:
        settings, implies = fallback
        return replace(flag, settings=settings), [Relaxation(
            "implied_co_occurrence",
            f"{flag.flag_id} in slot {slot_index}: every feasible setting also meets {', '.join(implies)}; "
            "that flag is masked in this slot",
            flag.flag_id, slot_index,
        )]
    relaxations = [Relaxation(
        "infeasible_stratum",
        f"{flag.flag_id} in slot {slot_index}: no feasible settings in its strata after {bound} resample(s); "
        "used the full ranges",
        flag.flag_id, slot_index,
    )]
    for attempt in range(1, bound + 1):
        settings = resample_settings(spec, card, flag, slot_index, attempt, relaxed=True, institution=institution,
                                     template=template)
        if probe(flag.flag_id, settings).ok:
            return replace(flag, settings=settings, strata=_full_strata(card)), relaxations
    profile = institution if institution is not None else active_profile()
    fallback: dict[str, Any] | None = {}
    if template is not None and code_values(card):
        # The defaults may post a type the slot's segment doesn't generate: only in-segment values are tried.
        fallback = next((s for s in _segment_fallbacks(card, profile, template) if probe(flag.flag_id, s).ok), None)
        if fallback is None:
            raise FeasibilityError(
                f"{flag.flag_id}: the card's positive example fails with every setting its slot's segment "
                f"({template.name}) supports"
            )
    else:
        outcome = probe(flag.flag_id, {})
        if not outcome.ok:
            # The defaults may use a type the institution doesn't offer: try an offered value.
            fallback = next((s for s in fallback_settings(card, profile) if probe(flag.flag_id, s).ok), None)
            if fallback is None:
                raise FeasibilityError(
                    f"{flag.flag_id}: the card's positive example fails even with its own defaults: "
                    + "; ".join(outcome.problems)
                )
    relaxations.append(Relaxation(
        "infeasible_settings",
        f"{flag.flag_id} in slot {slot_index}: no feasible settings in the full ranges; the slot uses the "
        "example's own defaults" + (f" with {fallback}" if fallback else ""),
        flag.flag_id, slot_index,
    ))
    return replace(flag, settings=fallback, strata={}), relaxations


def _segment_fallbacks(card: Card, profile: Profile, template: SegmentTemplate) -> list[dict[str, Any]]:
    """``fallback_settings`` kept to the code values the segment supports (``segment_dimension``)."""
    out = []
    for name, values in code_values(card).items():
        supported = set(segment_dimension(card, card.dimension(name), template).values or ())
        out += [{name: v} for v in values if v in supported and v in profile.offered]
    return out


def probe_allocation(
    spec: RunSpec,
    profiles: Mapping[str, FlagProfile],
    allocation: Allocation,
    probe: Probe,
    *,
    bound: int = DEFAULT_BOUND,
    institution: Profile | None = None,
    segments: Mapping[str, SegmentTemplate] | None = None,
) -> Allocation:
    """The allocation with every slot flag's settings made feasible (relaxations appended).

    ``segments``: the run's templates by segment id, so resampled settings stay inside each slot's segment.
    """
    slots = []
    relaxations = list(allocation.relaxations)
    for slot in allocation.slots:
        flags = []
        template = (segments or {}).get(slot.segment_id or "")
        for flag in slot.flags:
            fixed, relaxed = probe_flag(spec, profiles[flag.flag_id].card, flag, slot.index, probe, bound,
                                        institution=institution, template=template)
            flags.append(fixed)
            relaxations.extend(relaxed)
        slots.append(replace(slot, flags=tuple(flags)))
    return Allocation(tuple(slots), tuple(relaxations))
