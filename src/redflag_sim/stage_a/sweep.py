"""Variant sweep: replay the parameterized positive across and around every threshold.

1. ``plan_variants`` lists settings: for each dimension linked to a parameter, values
   just inside, at and just outside the threshold (integers ±1, amounts ±0.01, ratios
   ±0.01, day spans ±1 plus within-day timing extremes), the dimension's range
   endpoints, the values of unlinked dimensions, and pairwise boundary combinations
   (capped).
2. ``build_variants`` runs ``positive.build(settings)`` with the same seed for each,
   measures what was actually built and computes the expected verdict from the card
   (``oracle``).
3. ``judge`` runs a detector on every variant. Three parties must agree: the card
   (expected verdict), the example (realized == requested) and the detector.

   - realized != requested → example failure (the example author's problem)
   - oracle undefined → an edge question for the user, not a failure
   - inside an approximate threshold's margin → ``within_margin``: either result is fine
   - detector != oracle → detector failure, reported by condition and parameter

Approximate thresholds (R63, R64) are probed just outside their margin on each side,
never inside it; firm thresholds keep exact boundaries (``<`` vs ``<=``, timing extremes).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations, product
from pathlib import Path
from typing import Any

from redflag_sim.cards import Card
from redflag_sim.cards.render import format_value
from redflag_sim.cards.schema import VariationDimension
from redflag_sim.detect import DetectorResult, run_detector
from redflag_sim.institution_cards import variant_forbidden
from redflag_sim.institution_runtime import active_profile
from redflag_sim.stage_a.examples import (
    ExampleRun,
    realized_settings,
    run_example,
    settings_mismatches,
)
from redflag_sim.stage_a.oracle import Verdict, expected_verdict, minimum_counts
from redflag_sim.world.institution import Profile

MAX_PAIRWISE = 20
EARLY, LATE = "08:00", "17:00"


@dataclass(frozen=True)
class Variant:
    name: str
    settings: dict[str, Any]
    #: Parameters this variant probes (empty for unlinked-dimension variants).
    params: tuple[str, ...] = ()
    purpose: str = ""
    #: A person's verdict for this variant (permanent user example); overrides the oracle.
    expected: str | None = None


@dataclass(frozen=True)
class VariantRun:
    variant: Variant
    run: ExampleRun
    realized: dict[str, Any] = field(default_factory=dict)
    mismatches: tuple[str, ...] = ()
    verdict: Verdict | None = None
    #: Why the institution can't build these settings (decided by the parent, not the script).
    forbidden: str = ""

    @property
    def skipped(self) -> bool:
        """Not buildable at this institution: never run, and left out of the three-party agreement."""
        return bool(self.forbidden)


@dataclass(frozen=True)
class VariantOutcome:
    vrun: VariantRun
    #: "pass" | "detector_failure" | "example_failure" | "undefined" | "skipped" | "within_margin"
    #: | "not_buildable" (the institution profile forbids the settings; never run)
    status: str
    expected: str | None = None
    actual: str | None = None
    detail: str = ""
    result: DetectorResult | None = None

    @property
    def variant(self) -> Variant:
        return self.vrun.variant

    @property
    def realized(self) -> dict[str, Any]:
        return self.vrun.realized

    @property
    def ambiguous(self) -> tuple[str, ...]:
        return self.vrun.verdict.ambiguous if self.vrun.verdict is not None else ()


@dataclass(frozen=True)
class SweepResult:
    outcomes: tuple[VariantOutcome, ...]

    def _with(self, status: str) -> list[VariantOutcome]:
        return [o for o in self.outcomes if o.status == status]

    @property
    def detector_failures(self) -> list[VariantOutcome]:
        return self._with("detector_failure")

    @property
    def example_failures(self) -> list[VariantOutcome]:
        return self._with("example_failure")

    @property
    def not_buildable(self) -> list[VariantOutcome]:
        return self._with("not_buildable")

    @property
    def uncovered(self) -> list[str]:
        """Thresholds every planned variant of which the institution forbids: left untested."""
        refs: dict[str, bool] = {}
        for o in self.outcomes:
            for ref in o.variant.params:
                refs[ref] = refs.get(ref, False) or o.status != "not_buildable"
        return [ref for ref, covered in refs.items() if not covered]

    @property
    def questions(self) -> list[VariantOutcome]:
        """Variants whose boundary the card does not settle: undefined or ambiguous."""
        return [o for o in self.outcomes if o.status == "undefined" or (o.status != "example_failure" and o.ambiguous)]

    @property
    def passed(self) -> bool:
        return not self.detector_failures and not self.example_failures and not self.uncovered

    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {"variants": len(self.outcomes)}
        for o in self.outcomes:
            counts[o.status] = counts.get(o.status, 0) + 1
        counts["questions"] = len(self.questions)
        return counts


# --------------------------------------------------------------------------- planning
def _stat(d: VariationDimension) -> str | None:
    return (d.measure or {}).get("stat")


def _clean(value: float, unit: str) -> float | int:
    if unit in ("count", "days"):
        return round(value)
    return round(value, 2)


def _steps(card: Card, ref: str) -> tuple[float, float]:
    """(step, at) for a parameter: the smallest meaningful change and the threshold value."""
    p = card.param(ref)
    step = {"count": 1, "days": 1, "usd": 0.01, "ratio": 0.01}.get(p.unit, 0)
    return step, p.value


#: Units whose thresholds are numbers the sweep can step around.
NUMERIC_UNITS = ("count", "days", "usd", "ratio")


def _outside(card: Card, ref: str) -> float:
    """The closest value on the failing side of a threshold (outside its margin, if any)."""
    p = card.param(ref)
    step, at = _steps(card, ref)
    margin = p.effective_margin
    if margin:
        return at - margin - step if p.comparison in (">=", ">") else at + margin + step
    if p.comparison in (">=", ">"):
        return at - step if p.comparison == ">=" else at
    return at + step if p.comparison == "<=" else at


def _inside(card: Card, ref: str) -> float:
    """The closest value on the passing side of a threshold (outside its margin, if any)."""
    p = card.param(ref)
    step, at = _steps(card, ref)
    margin = p.effective_margin
    if margin and p.comparison in (">=", ">", "<=", "<"):
        return at + margin + step if p.comparison in (">=", ">") else at - margin - step
    return {">": at + step, "<": at - step}.get(p.comparison, at)


def _valid(d: VariationDimension, unit: str, value: float) -> bool:
    if unit == "ratio":
        return 0 < value <= 1
    if _stat(d) == "outflow_delay_days":
        return value >= 0
    return value >= 1 if unit in ("count", "days") else value > 0


def _pins(card: Card, settings: dict[str, Any]) -> dict[str, Any]:
    """Pin count dimensions at their minimum when a span is varied, so the span decides alone."""
    spans = [card.dimension(k) for k in settings if k in _dim_names(card) and _stat(card.dimension(k)) == "span_days"]
    pins: dict[str, Any] = {}
    for span in spans:
        for d, minimum in minimum_counts(card, span):
            if d.name not in settings:
                pins[d.name] = minimum
    return pins


def _dim_names(card: Card) -> set[str]:
    return {d.name for d in card.variation_dimensions}


def _threshold_variants(card: Card, d: VariationDimension, ref: str) -> list[Variant]:
    p = card.param(ref)
    if p.unit not in NUMERIC_UNITS or p.comparison == "multiple_of":
        return []  # codes, states and roundness rules are covered by the dimension's values
    step, at = _steps(card, ref)
    if p.effective_margin and p.comparison in (">=", ">", "<=", "<"):
        # Approximate: inside the margin either result is fine, so probe just outside it.
        out = [({d.name: value}, f"{ref} margin edge")
               for value in dict.fromkeys(_clean(v, p.unit) for v in (_outside(card, ref), _inside(card, ref)))
               if _valid(d, p.unit, value)]
        return [Variant("", {**s, **_pins(card, s)}, (ref,), purpose) for s, purpose in out]
    candidates = [at - step, at, at + step]
    if p.unit == "usd" and _stat(d) == "amount":
        # With a round-amount rule, also step on its grid, so a boundary case stays round, and
        # probe the edge of a near-round tolerance (just inside and just outside it).
        for m, tolerance in _round_units(card):
            candidates += [at - m, at + m]
            if tolerance:
                candidates += [at + m * tolerance, at + m * tolerance + 0.01]
    out = []
    for value in dict.fromkeys(_clean(v, p.unit) for v in candidates):
        if _valid(d, p.unit, value):
            out.append(({d.name: value}, f"{ref} threshold"))
    if _stat(d) == "span_days":
        # Within-day timing extremes: a span that is short in hours but long in calendar
        # days, and the reverse. This is where calendar days and rolling hours differ.
        out.append(({d.name: _clean(at, "days"), f"{d.name}_start_time": EARLY,
                     f"{d.name}_end_time": LATE}, f"{ref} longest same-span timing"))
        out.append(({d.name: _clean(at + 1, "days"), f"{d.name}_start_time": LATE,
                     f"{d.name}_end_time": EARLY}, f"{ref} shortest next-span timing"))
    return [Variant("", {**s, **_pins(card, s)}, (ref,), purpose) for s, purpose in out]


def _round_units(card: Card) -> list[tuple[float, float]]:
    """``(step, tolerance)`` of the card's round-amount rules (``multiple_of`` in usd)."""
    return [(card.param(r).value, card.param(r).tolerance or 0) for r in card.param_refs()
            if card.param(r).comparison == "multiple_of" and card.param(r).unit == "usd"]


def _range_variants(d: VariationDimension) -> list[Variant]:
    if d.values is not None:
        return [Variant("", {d.name: v}, d.params, f"{d.name} value") for v in d.values]
    if d.range is None:
        return []
    return [Variant("", {d.name: v}, d.params, f"{d.name} range end") for v in d.range]


def _pairwise(card: Card, limit: int) -> list[Variant]:
    linked = [(d, ref) for d in card.variation_dimensions for ref in d.params[:1]
              if card.param(ref).unit in NUMERIC_UNITS and card.param(ref).comparison != "multiple_of"]
    out = []
    for (da, ra), (db, rb) in combinations(linked, 2):
        if da.name == db.name:
            continue
        a_values = [_clean(_inside(card, ra), card.param(ra).unit), _clean(_outside(card, ra), card.param(ra).unit)]
        b_values = [_clean(_inside(card, rb), card.param(rb).unit), _clean(_outside(card, rb), card.param(rb).unit)]
        for va, vb in product(a_values, b_values):
            if not (_valid(da, card.param(ra).unit, va) and _valid(db, card.param(rb).unit, vb)):
                continue
            s = {da.name: va, db.name: vb}
            out.append(Variant("", {**s, **_pins(card, s)}, (ra, rb), "pairwise boundary"))
    return out[:limit]


def _inside_a_margin(card: Card, settings: dict[str, Any]) -> bool:
    """Whether a setting lies inside an approximate threshold's margin (never planned, R64)."""
    for name, value in settings.items():
        if name not in _dim_names(card) or not isinstance(value, int | float):
            continue
        for ref in card.dimension(name).params:
            p = card.param(ref)
            if p.effective_margin and abs(value - p.value) <= p.effective_margin + 1e-9:
                return True
    return False


def user_variants(examples: Iterable[tuple[str, dict[str, Any]]]) -> list[Variant]:
    """Permanent user examples (``questions.load_user_examples``) as variants with a fixed verdict."""
    return [
        Variant(f"{name} ({_describe(ex['settings']) or 'defaults'})", dict(ex["settings"]), (),
                "user example", ex["expected"])
        for name, ex in examples
    ]


def _describe(settings: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v}" for k, v in settings.items())


def plan_variants(card: Card, *, max_pairwise: int = MAX_PAIRWISE) -> list[Variant]:
    """Deterministic list of variant settings for a card (deduplicated, in plan order)."""
    planned: list[Variant] = []
    for d in card.variation_dimensions:
        for ref in d.params:
            planned += _threshold_variants(card, d, ref)
        planned += _range_variants(d)
    planned += _pairwise(card, max_pairwise)
    seen: set[tuple[tuple[str, Any], ...]] = set()
    out = []
    for v in planned:
        key = tuple(sorted(v.settings.items()))
        if key in seen or _inside_a_margin(card, v.settings):
            continue
        seen.add(key)
        out.append(Variant(_describe(v.settings), v.settings, v.params, v.purpose))
    return out


# --------------------------------------------------------------------------- running
def build_variants(
    card: Card, positive: Path, out_dir: Path, *, limit: int | None = None, variants: Iterable[Variant] | None = None,
    institution: Profile | None = None,
) -> list[VariantRun]:
    """Run the positive once per variant and compute each variant's expected verdict.

    Variants the institution profile forbids (``variant_forbidden``) are not run; an institution
    error a run reports by itself is an example failure like any other.
    """
    planned = list(variants) if variants is not None else plan_variants(card)
    if limit is not None:
        planned = planned[:limit]
    profile = institution if institution is not None else active_profile()
    runs = []
    for i, variant in enumerate(planned):
        reason = variant_forbidden(card, profile, variant.settings)
        if reason:
            not_run = ExampleRun(name=f"v{i:02d}", script=positive, ok=False, error=reason, requested=variant.settings)
            runs.append(VariantRun(variant, not_run, forbidden=reason))
            continue
        run = run_example(positive, out_dir / f"v{i:02d}", settings=variant.settings, institution=profile)
        if not run.ok:
            runs.append(VariantRun(variant, run))
            continue
        realized = realized_settings(card, run)
        mismatches = tuple(settings_mismatches(card, variant.settings, realized))
        if mismatches:
            verdict = None
        elif variant.expected is not None:
            verdict = Verdict(variant.expected, ())
        else:
            verdict = expected_verdict(card, realized)
        runs.append(VariantRun(variant, run, realized, mismatches, verdict))
    return runs


def _actual(result: DetectorResult, expected: str) -> str:
    if not result.ok:
        return "error"
    if result.fired and expected == "fire" and not result.covers_evidence:
        return "fired without citing evidence"
    return "fired" if result.fired else "silent"


def judge(card: Card, detector: Path, variants: list[VariantRun]) -> SweepResult:
    """Run ``detector`` on every variant and compare it with the card's expected verdict."""
    outcomes = []
    for vr in variants:
        if vr.skipped:
            outcomes.append(VariantOutcome(vr, "not_buildable", detail=vr.forbidden))
            continue
        if not vr.run.ok:
            outcomes.append(VariantOutcome(vr, "example_failure", detail=f"failed to run: {vr.run.error}"))
            continue
        if vr.mismatches:
            outcomes.append(VariantOutcome(vr, "example_failure", detail="; ".join(vr.mismatches)))
            continue
        verdict = vr.verdict
        expected = verdict.expected if verdict is not None else None
        result = run_detector(
            detector, vr.run.observable_dir, flag_id=card.id,
            evidence_txn_ids=list(vr.run.evidence_txn_ids) if expected == "fire" else None,
        )
        actual = _actual(result, expected or "silent")
        if expected is None:
            status = "skipped" if verdict is not None and verdict.indeterminate else "undefined"
            outcomes.append(VariantOutcome(vr, status, None, actual, result=result))
            continue
        if expected == "either" and result.ok:
            outcomes.append(VariantOutcome(vr, "within_margin", expected, actual, result=result))
            continue
        if expected == "either":
            outcomes.append(VariantOutcome(vr, "detector_failure", expected, actual, result.error, result))
            continue
        wanted = "fired" if expected == "fire" else "silent"
        status = "pass" if actual == wanted else "detector_failure"
        detail = result.error if not result.ok else ""
        outcomes.append(VariantOutcome(vr, status, expected, actual, detail, result))
    return SweepResult(tuple(outcomes))


def explain(card: Card, outcome: VariantOutcome) -> str:
    """A variant failure for the detector author: settings and parameters, never data."""
    params = []
    for ref in outcome.variant.params:
        p = card.param(ref)
        params.append(f"{ref} ({card.condition(ref.partition('.')[0]).text.strip()} "
                      f"threshold: {p.comparison} {format_value(p)})")
    target = "; ".join(params) or "a dimension no condition constrains (the verdict must not change)"
    return (
        f"variant with {outcome.variant.name}: probes {target}; expected "
        f"{outcome.expected}, got {outcome.actual}."
        + (f" {outcome.detail}" if outcome.detail else "")
    )
