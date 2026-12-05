"""The coverage allocator: a run spec plus card profiles in, N slots out (pure and deterministic).

Steps, in order (relaxations are named, never silent):

1. **Place flags.** Each targeted flag ``k`` times, round by round, preferring empty
   slots, then slots with room whose flags are compatible. A flag that fits nowhere
   is *left out* or *under-placed*. Empty slots are filled with the least-placed flag.
2. **Multi-flag slots.** Add a compatible flag to single-flag slots (from the end)
   until ``min_multi`` slots are multi-flag, where the cards allow.
3. **Arrangement and timing.** Each multi-flag slot gets ``same_customer`` or
   ``linked`` and ``concurrent`` or ``sequential``, alternating across the run.
   ``concurrent`` needs both: ``check_conflicts`` passes on overlapping windows, and the
   cards' measured transaction codes are disjoint. Otherwise it is ``sequential``,
   with gaps at least as long as the longer card's window.
4. **Settings.** Per flag and dimension, the range is split into as many strata as
   the flag has placements; each placement draws from its own stratum (assigned by a
   seeded permutation, independently per dimension). The range first loses each
   approximate threshold's margin band (``usable_range``): inside it the card doesn't
   say whether the red flag is present, so it can't be labelled (R64).
5. **Dates.** Windows are spread across the period, each at least ``history_months``
   after its start, and the slot's history starts ``history_months`` before its first
   window.

With **segments** (R94), every slot also gets one segment that each of its flags fits
(``segments.fit``): a flag joins a slot only if they share a segment, a flag's repeated
placements are spread round-robin over its segments (ties broken by a named draw), and a
categorical setting whose values are transaction codes keeps only the codes the segment
generates (``fit.supported``). Each slot then gets ``MAX_SLOT_PROFILES`` true profiles drawn
from its segment, for the episode's bank customers. A flag that fits none of the run's
segments (or that the user left out of every segment it fits) is refused with the reasons.

"Compatible" means some arrangement and timing passes ``check_conflicts`` on
interventions shaped like each card's positive example (``FlagProfile``).
"""

from __future__ import annotations

import calendar
import dataclasses
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from types import MappingProxyType
from typing import Any

import numpy as np

from redflag_sim.cards import Card
from redflag_sim.cards.schema import VariationDimension
from redflag_sim.cards.scope import measured_codes
from redflag_sim.seeding import derive_draw_seed, derive_effective_seed
from redflag_sim.segments import fit
from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.segments.truth import draw_true_profile
from redflag_sim.stage_b.ground_truth import plain_name
from redflag_sim.stage_b.spec import (
    MAX_SLOT_PROFILES,
    Allocation,
    Relaxation,
    RunSpec,
    Slot,
    SlotFlag,
    shared_seed,
)
from redflag_sim.world.codes import CODES
from redflag_sim.world.core import Account, Customer, World
from redflag_sim.world.institution import Profile
from redflag_sim.world.interventions import (
    Intervention,
    InterventionConflict,
    check_conflicts,
)

#: Stats whose settings are whole numbers.
INT_STATS = frozenset({
    "count", "span_days", "distinct_accounts", "distinct_branches", "distinct_branch_states",
    "outflow_delay_days",
})
#: Extra days in every flag window, so a burst can step around Sundays.
WINDOW_PADDING_DAYS = 2
#: A card with no ``days`` thresholds still gets a window this long.
DEFAULT_WINDOW_DAYS = 7
SAME_CUSTOMER, LINKED = "same_customer", "linked"
CONCURRENT, SEQUENTIAL = "concurrent", "sequential"


class AllocationError(ValueError):
    """The run cannot be planned at all (unknown flag, run period too short, a flag fitting no segment)."""


#: The reason given for a segment the user chose to leave a flag out of (R92a).
LEFT_OUT_REASON = "you chose to leave it out of this segment."
_NO_LEFT_OUT: Mapping[str, Sequence[str]] = MappingProxyType({})


@dataclass(frozen=True)
class FlagProfile:
    """What the allocator needs to know about one approved card.

    ``interventions`` are ``(name, replace)`` pairs shaped like the card's positive
    example's interventions (``feasibility.flag_profile`` reads them from its built world).
    """

    card: Card
    interventions: tuple[tuple[str, str | None], ...] = ()

    @property
    def flag_id(self) -> str:
        return self.card.id

    @property
    def replaces(self) -> tuple[str, ...]:
        return tuple(r for _, r in self.interventions if r)

    @property
    def intervention_names(self) -> tuple[str, ...]:
        return tuple(n for n, _ in self.interventions)


# ----------------------------------------------------------------------------- dates
def months_before(day: date, months: int) -> date:
    """The same day ``months`` calendar months earlier, clamped to the month's end."""
    total = day.year * 12 + (day.month - 1) - months
    year, month = divmod(total, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def first_window_day(period_start: date, history_months: int) -> date:
    """The first day a window may start: ``history_months`` of history fit before it."""
    day = months_before(period_start, -history_months)
    while months_before(day, history_months) < period_start:
        day += timedelta(days=1)
    return day


# ------------------------------------------------------------------------- card facts
def card_window_days(card: Card) -> int:
    """How long the card's pattern can last: its ``days`` thresholds added up (e.g. 30 + 7)."""
    total = 0
    for ref in card.param_refs():
        p = card.param(ref)
        if p.unit == "days" and p.comparison in ("<=", "<"):
            total += math.ceil(p.value)
    return total or DEFAULT_WINDOW_DAYS


def flag_window_days(card: Card) -> int:
    """The window a slot gives one flag: long enough for any setting in the card's ranges."""
    spans = sum(
        math.ceil(d.range[1]) for d in card.variation_dimensions
        if d.range and (d.measure or {}).get("stat") in ("span_days", "outflow_delay_days")
    )
    return max(card_window_days(card), spans) + WINDOW_PADDING_DAYS


# ---------------------------------------------------------------------- compatibility
def _customer(i: int) -> Customer:
    return Customer(f"probe{i}", f"c{i}", "individual", "", "", date(2000, 1, 1), "US", None, "retail")


def _account(customer: Customer) -> Account:
    from decimal import Decimal

    return Account(f"{customer.customer_id}a", customer.customer_id, f"{customer.handle}/a0", "checking",
                   date(2000, 1, 1), Decimal(0), "USD", "")


def _check(profiles: Sequence[FlagProfile], arrangement: str, windows: Sequence[tuple[date, date]]) -> None:
    """Raise ``InterventionConflict`` if the profiles' interventions conflict in these windows."""
    existing: list[Intervention] = []
    for i, (profile, window) in enumerate(zip(profiles, windows, strict=True)):
        customer = _customer(0 if arrangement == SAME_CUSTOMER else i)
        for name, replace in profile.interventions:
            new = Intervention(customer, _account(customer), window, rule=None, replace=replace,  # type: ignore[arg-type]
                               evidence=profile.flag_id, name=name)
            check_conflicts(existing, new)
            existing.append(new)


def _codes_disjoint(profiles: Sequence[FlagProfile]) -> bool:
    seen: set[str] = set()
    for p in profiles:
        codes = measured_codes(p.card)
        if seen & codes:
            return False
        seen |= codes
    return True


def allowed_configs(profiles: Sequence[FlagProfile]) -> list[tuple[str, str]]:
    """The (arrangement, timing) pairs these flags can share a slot under."""
    base = date(2000, 1, 3)
    overlapping = [(base, base + timedelta(days=9))] * len(profiles)
    apart = [(base + timedelta(days=100 * i), base + timedelta(days=100 * i + 9)) for i in range(len(profiles))]
    out = []
    for arrangement in (SAME_CUSTOMER, LINKED):
        for timing, windows in ((CONCURRENT, overlapping), (SEQUENTIAL, apart)):
            if timing == CONCURRENT and not _codes_disjoint(profiles):
                continue
            try:
                _check(profiles, arrangement, windows)
            except InterventionConflict:
                continue
            out.append((arrangement, timing))
    return out


def simulate_conflicts(slot: Slot, profiles: Sequence[FlagProfile]) -> None:
    """Raise ``InterventionConflict`` if the slot's planned windows make its flags conflict."""
    by_id = {p.flag_id: p for p in profiles}
    ordered = [by_id[f.flag_id] for f in slot.flags]
    arrangement = SAME_CUSTOMER if slot.arrangement in ("single", SAME_CUSTOMER) else LINKED
    _check(ordered, arrangement, [(f.window_start, f.window_end) for f in slot.flags])


# --------------------------------------------------------------------------- settings
def value_kind(d: VariationDimension) -> str:
    if d.values is not None:
        return "values"
    stat = (d.measure or {}).get("stat")
    if stat in INT_STATS:
        return "int"
    if stat is None and all(float(v).is_integer() for v in d.range or ()):
        return "int"
    return "decimal"


#: How far a built value may sit from the requested one, by measure stat (as ``settings_mismatches``).
_MATCH_TOLERANCE = {"outflow_delay_days": 1.0, "debit_credit_ratio": 0.01}


def usable_range(card: Card, d: VariationDimension) -> tuple[float, float] | None:
    """The dimension's range without the margin bands of its approximate thresholds (R64).

    A value is kept clear of ``value ± margin`` by the match tolerance plus one step, so a
    build that lands within tolerance of the setting is still outside the margin. Only the
    firing side is kept (``>=``/``>``: above the band, ``<=``/``<``: below it). ``None``
    when nothing is left; the caller then uses the full range and the feasibility probe
    rejects the draws that land in a margin.
    """
    if d.range is None:
        return None
    lo, hi = float(d.range[0]), float(d.range[1])
    stat = (d.measure or {}).get("stat")
    step = (1.0 if value_kind(d) == "int" else 0.01) + _MATCH_TOLERANCE.get(stat or "", 0.0)
    for ref in d.params:
        p = card.param(ref)
        margin = p.effective_margin
        if not margin or not isinstance(p.value, int | float):
            continue
        if p.comparison in (">=", ">"):
            lo = max(lo, float(p.value) + margin + step)
        elif p.comparison in ("<=", "<"):
            hi = min(hi, float(p.value) - margin - step)
    return (lo, hi) if lo <= hi else None


def strata(d: VariationDimension, n: int, bounds: tuple[float, float] | None = None) -> list[list[Any]]:
    """``n`` strata covering the dimension (or ``bounds`` inside it): ``[low, high]`` bounds, or value lists."""
    kind = value_kind(d)
    if kind == "values":
        values = list(d.values or ())
        out = []
        for j in range(n):
            chunk = values[j * len(values) // n:(j + 1) * len(values) // n]
            out.append(chunk or [values[j % len(values)]])
        return out
    lo, hi = bounds or d.range  # type: ignore[misc]
    if kind == "int":
        lo_i, hi_i = math.ceil(lo), math.floor(hi)
        count = hi_i - lo_i + 1
        out = []
        for j in range(n):
            a = lo_i + (j * count) // n
            b = max(a, lo_i + ((j + 1) * count) // n - 1)
            out.append([a, min(b, hi_i)])
        return out
    return [[lo + (hi - lo) * j / n, lo + (hi - lo) * (j + 1) / n] for j in range(n)]


def draw_value(d: VariationDimension, stratum: list[Any], rng: np.random.Generator) -> Any:
    kind = value_kind(d)
    if kind == "values":
        return stratum[int(rng.integers(0, len(stratum)))]
    a, b = stratum
    if kind == "int":
        return int(rng.integers(a, b + 1))
    low, high = math.ceil(a * 100) / 100, math.floor(b * 100) / 100
    if high < low:
        return round(a, 2)
    value = round(float(rng.uniform(low, high)), 2)
    return min(max(value, low), high)


def _rng(spec: RunSpec, name: str) -> np.random.Generator:
    return np.random.default_rng(derive_draw_seed(spec.seed, f"{spec.run_id}/{name}"))


def resample_settings(
    spec: RunSpec, card: Card, flag: SlotFlag, slot_index: int, attempt: int, *, relaxed: bool = False,
    institution: Profile | None = None, template: SegmentTemplate | None = None,
) -> dict[str, Any]:
    """A fresh settings vector for a slot flag: in its strata, or over each full range when ``relaxed``.

    ``template``: the slot's segment; categorical code settings stay inside what it generates.
    """
    rng = _rng(spec, f"resample/{slot_index}/{flag.flag_id}/{attempt}/{int(relaxed)}")
    out = {}
    for d in card.variation_dimensions:
        d = segment_dimension(card, offered_dimension(d, institution), template)
        if relaxed or d.name not in flag.strata:
            stratum = strata(d, 1, usable_range(card, d))[0]
        else:
            stratum = flag.strata[d.name]
        out[d.name] = draw_value(d, stratum, rng)
    return out


# --------------------------------------------------------------------------- allocate
def _place(
    spec: RunSpec, profiles: Mapping[str, FlagProfile], eligible: Mapping[str, Sequence[str]] | None = None,
) -> tuple[list[list[str]], list[Relaxation]]:
    """``eligible``: per flag, the segments it fits (runs with segments); flags share a slot only
    when they share a segment."""
    n, flags, k = spec.n_episodes, list(spec.flag_ids), spec.effective_k
    slots: list[list[str]] = [[] for _ in range(n)]
    counts = dict.fromkeys(flags, 0)
    relaxations: list[Relaxation] = []

    def shared(group: Sequence[str]) -> bool:
        if eligible is None:
            return True
        common = set(eligible[group[0]])
        for f in group[1:]:
            common &= set(eligible[f])
        return bool(common)

    def fits(slot: list[str], flag: str) -> bool:
        if flag in slot or len(slot) >= spec.max_flags:
            return False
        if not slot:
            return True
        return shared([*slot, flag]) and bool(allowed_configs([profiles[f] for f in [*slot, flag]]))

    for _ in range(k):
        for flag in flags:
            options = [i for i, s in enumerate(slots) if fits(s, flag)]
            if options:
                best = min(options, key=lambda i: (len(slots[i]), i))
                slots[best].append(flag)
                counts[flag] += 1
    for flag in flags:
        if counts[flag] == 0:
            relaxations.append(Relaxation(
                "left_out", f"{flag} was left out: {n} slot(s) cannot hold every targeted flag", flag))
        elif counts[flag] < k:
            relaxations.append(Relaxation(
                "under_placed", f"{flag} is placed {counts[flag]} time(s) instead of {k}", flag))
    for slot in slots:
        if not slot:
            flag = min(flags, key=lambda f: (counts[f], flags.index(f)))
            slot.append(flag)
            counts[flag] += 1

    wanted = spec.min_multi
    multi = sum(len(s) > 1 for s in slots)
    for i in range(n - 1, -1, -1):
        if multi >= wanted:
            break
        if len(slots[i]) != 1:
            continue
        candidates = sorted((f for f in flags if fits(slots[i], f)), key=lambda f: (counts[f], flags.index(f)))
        if candidates:
            slots[i].append(candidates[0])
            counts[candidates[0]] += 1
            multi += 1
    if multi < wanted:
        relaxations.append(Relaxation(
            "multi_flag", f"only {multi} multi-flag slot(s) instead of {wanted}: not enough slots or "
            "compatible flags" + (" sharing a segment" if eligible is not None else "")))
    return slots, relaxations


# --------------------------------------------------------------------------- segments
def eligible_segments(
    flag_ids: Sequence[str], cards: Mapping[str, Card], templates: Sequence[SegmentTemplate],
    left_out: Mapping[str, Sequence[str]] = _NO_LEFT_OUT,
) -> dict[str, list[str]]:
    """Per flag, the segment ids it fits (in the templates' order). Refuses a flag that fits none
    (``AllocationError``), naming it plainly with the reasons.

    A segment the user left the flag out of (``left_out``) counts as not fitting.
    """
    out: dict[str, list[str]] = {}
    refused = []
    for flag in flag_ids:
        card = cards[flag]
        fitting, reasons = [], []
        for t in templates:
            if t.segment_id in left_out.get(flag, ()):
                reasons.append(f"{t.name}: {LEFT_OUT_REASON}")
                continue
            problems = fit.fits(card, t)
            if problems:
                reasons += problems
            else:
                fitting.append(t.segment_id)
        if not fitting:
            refused.append(f"{plain_name(flag)} fits none of this run's segments. " + " ".join(reasons))
        out[flag] = fitting
    if refused:
        raise AllocationError(" ".join(refused))
    return out


def _assign_segments(spec: RunSpec, slots: list[list[str]], eligible: Mapping[str, Sequence[str]]) -> list[str]:
    """One segment per slot that every flag in it fits, spreading each flag's placements
    round-robin over its segments; ties are broken by a named draw per slot."""
    used: dict[str, dict[str, int]] = {f: {} for f in spec.flag_ids}
    out = []
    for i, flags in enumerate(slots):
        common = sorted(set.intersection(*(set(eligible[f]) for f in flags)))
        order = [common[int(j)] for j in _rng(spec, f"segment/{i}").permutation(len(common))]
        best = min(order, key=lambda s: (sum(used[f].get(s, 0) for f in flags), order.index(s)))
        for f in flags:
            used[f][best] = used[f].get(best, 0) + 1
        out.append(best)
    return out


def segment_dimension(card: Card, d: VariationDimension, template: SegmentTemplate | None) -> VariationDimension:
    """``d`` keeping only the transaction codes the segment generates (``fit.supported``).

    Only categorical dimensions whose values are all codes change: their values keep the
    alternatives the segment supports for the conditions counting those codes. If none is left
    the dimension is unchanged (the flag then doesn't fit the segment and is never placed there).
    """
    if template is None or not d.values or not all(isinstance(v, str) and v in CODES for v in d.values):
        return d
    values = set(d.values)
    related = [c.id for c, kinds in zip(card.conditions, fit.condition_kinds(card), strict=True) if kinds & values]
    allowed: set[str] = set()
    for cid in related:
        allowed |= fit.supported(card, template, cid)
    if not related:
        allowed = set(template.kinds())
    kept = tuple(v for v in d.values if v in allowed)
    return dataclasses.replace(d, values=kept) if kept and len(kept) < len(d.values) else d


def slot_profiles(
    slot: Slot, template: SegmentTemplate, institution: Profile | None = None, n: int = MAX_SLOT_PROFILES,
) -> tuple[dict[str, Any], ...]:
    """``n`` true profiles from the slot's segment, drawn under ``slot/{index}/profile/{n}`` with the slot's seed."""
    world = World(seed=slot.seed, branch_seed=slot.branch_seed, institution=institution)
    return tuple(draw_true_profile(world, template, f"slot/{slot.index}/profile/{j}").to_dict() for j in range(n))


def _configs(slots: list[list[str]], profiles: Mapping[str, FlagProfile]) -> list[tuple[str, str]]:
    out = []
    j = 0
    want_concurrent = True
    for flags in slots:
        if len(flags) == 1:
            out.append(("single", "single"))
            continue
        allowed = allowed_configs([profiles[f] for f in flags])
        preferred = (SAME_CUSTOMER, LINKED)[j % 2]
        j += 1
        arrangement = preferred if any(a == preferred for a, _ in allowed) else allowed[0][0]
        timings = [t for a, t in allowed if a == arrangement]
        if CONCURRENT in timings:
            timing = CONCURRENT if want_concurrent or SEQUENTIAL not in timings else SEQUENTIAL
            want_concurrent = not want_concurrent
        else:
            timing = timings[0]
        out.append((arrangement, timing))
    return out


def offered_dimension(d: VariationDimension, institution: Profile | None) -> VariationDimension:
    """``d`` without the transaction types the institution doesn't offer (R80).

    Only categorical dimensions whose values are all codes change; if no value is offered the
    dimension is left as it is (the card is then unrunnable and never reaches a run).
    """
    if institution is None or not d.values or not all(isinstance(v, str) and v in CODES for v in d.values):
        return d
    kept = tuple(v for v in d.values if v in institution.offered)
    return dataclasses.replace(d, values=kept) if kept and len(kept) < len(d.values) else d


def not_offered_relaxations(spec: RunSpec, profiles: Mapping[str, FlagProfile],
                            institution: Profile | None) -> list[Relaxation]:
    out = []
    for flag in spec.flag_ids:
        for d in profiles[flag].card.variation_dimensions:
            kept = offered_dimension(d, institution)
            if kept is not d:
                gone = [v for v in d.values or () if v not in (kept.values or ())]
                out.append(Relaxation(
                    "not_offered",
                    f"{flag}: {d.name} {', '.join(map(str, gone))} not available at this institution; "
                    "episodes use the other values",
                    flag,
                ))
    return out


def _settings(
    spec: RunSpec, slots: list[list[str]], profiles: Mapping[str, FlagProfile], institution: Profile | None = None,
    templates: Sequence[SegmentTemplate | None] | None = None,
) -> dict[tuple[int, str], tuple[dict[str, Any], dict[str, list[Any]]]]:
    """``templates``: each slot's segment, if the run has segments (categorical code values stay
    inside what the segment generates)."""
    out: dict[tuple[int, str], tuple[dict[str, Any], dict[str, list[Any]]]] = {}
    for flag in spec.flag_ids:
        placements = [i for i, s in enumerate(slots) if flag in s]
        if not placements:
            continue
        values: dict[int, dict[str, Any]] = {i: {} for i in placements}
        bounds: dict[int, dict[str, list[Any]]] = {i: {} for i in placements}
        card = profiles[flag].card
        for d in card.variation_dimensions:
            d = offered_dimension(d, institution)
            rng = _rng(spec, f"settings/{flag}/{d.name}")
            layers = strata(d, len(placements), usable_range(card, d))
            order = rng.permutation(len(placements))
            for j, i in enumerate(placements):
                stratum = layers[int(order[j])]
                kept = segment_dimension(card, d, templates[i] if templates else None)
                if kept is not d:  # the segment narrows the values: keep the stratum's, else all it allows
                    stratum = [v for v in stratum if v in (kept.values or ())] or list(kept.values or ())
                values[i][d.name] = draw_value(d, stratum, rng)
                bounds[i][d.name] = list(stratum)
        for i in placements:
            out[(i, flag)] = (values[i], bounds[i])
    return out


def allocate(
    spec: RunSpec,
    profiles: Mapping[str, FlagProfile],
    institution: Profile | None = None,
    *,
    segments: Sequence[SegmentTemplate] = (),
    left_out: Mapping[str, Sequence[str]] = _NO_LEFT_OUT,
) -> Allocation:
    """Plan the run's slots. Pure: same spec, profiles, institution and segments give the same allocation.

    With an ``institution``, categorical settings never name a type it doesn't offer. With
    ``segments``, each slot gets a segment all its flags fit and true profiles drawn from it;
    ``left_out`` names, per flag, segments the user chose not to place it in.
    """
    unknown = [f for f in spec.flag_ids if f not in profiles]
    if unknown:
        raise AllocationError(f"no approved card profile for {', '.join(unknown)}")
    templates = {t.segment_id: t for t in sorted(segments, key=lambda t: t.segment_id)}
    eligible = (eligible_segments(spec.flag_ids, {f: profiles[f].card for f in spec.flag_ids},
                                  list(templates.values()), left_out) if templates else None)
    placed, relaxations = _place(spec, profiles, eligible)
    chosen = _assign_segments(spec, placed, eligible) if eligible is not None else None
    slot_templates = [templates[s] for s in chosen] if chosen is not None else None
    configs = _configs(placed, profiles)
    settings = _settings(spec, placed, profiles, institution, slot_templates)
    relaxations = [*relaxations, *not_offered_relaxations(spec, profiles, institution)]
    first_day = first_window_day(spec.period_start, spec.history_months)
    usable = (spec.period_end - first_day).days + 1
    branch_seed = shared_seed(spec, "branches")
    n = spec.n_episodes
    slots = []
    for i, (flags, (arrangement, timing)) in enumerate(zip(placed, configs, strict=True)):
        lengths = [flag_window_days(profiles[f].card) for f in flags]
        gap = max(card_window_days(profiles[f].card) for f in flags) if timing == SEQUENTIAL else 0
        span = max(lengths) if timing != SEQUENTIAL else sum(lengths) + gap * (len(flags) - 1)
        free = usable - span
        if free < 0:
            raise AllocationError(
                f"the run period is too short: slot {i} ({', '.join(flags)}) needs {span} days after "
                f"{spec.history_months} months of history, but only {usable} are left"
            )
        jitter = float(_rng(spec, f"dates/{i}").uniform(0, 1))
        cursor = first_day + timedelta(days=int(free * (i + jitter) / n))
        slot_flags = []
        for flag, length in zip(flags, lengths, strict=True):
            start = cursor
            end = start + timedelta(days=length - 1)
            values, bounds = settings[(i, flag)]
            slot_flags.append(SlotFlag(flag, values, start, end, bounds))
            if timing == SEQUENTIAL:
                cursor = end + timedelta(days=gap + 1)
        earliest = min(f.window_start for f in slot_flags)
        slot = Slot(
            index=i,
            flags=tuple(slot_flags),
            arrangement=arrangement,
            timing=timing,
            history_start=max(spec.period_start, months_before(earliest, spec.history_months)),
            seed=derive_effective_seed(spec.seed, {"purpose": "episode"}, spec.run_id, i),
            branch_seed=branch_seed,
            min_gap_days=gap,
            period_end=spec.period_end,
        )
        if slot_templates is not None:
            template = slot_templates[i]
            slot = dataclasses.replace(slot, segment_id=template.segment_id,
                                       profiles=slot_profiles(slot, template, institution))
        slots.append(slot)
    return Allocation(tuple(slots), tuple(relaxations))
