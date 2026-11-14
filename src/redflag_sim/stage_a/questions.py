"""Edge questions from boundaries the card does not settle, and applying the user's answers (R30).

Edge questions come only from the sweep: one per parameter whose two readings
(calendar days vs rolling hours) disagree on a variant and that no person has
confirmed. The text uses the variant's concrete times and the parameter's ``why``.

Answers, all pure functions returning an ``AnswerEffect`` (the caller persists):

- **Scenario agree:** recorded.
- **Scenario disagree:** the user says which part is wrong: a parameter value (it is
  changed) or the verdict (the scenario becomes a permanent user example with the
  user's verdict). Either way the version is bumped and Stage A must rerun.
- **Edge yes / no:** sets the parameter's semantics (confirmed); version bumped; rerun.
- **Not sure:** blocks approval until answered, or until the user leaves the case out
  of the variation range (``exclude_edge``). Both are recorded.

Permanent user examples are stored as settings overrides of the positive in
``cards/<id>/examples/user_<n>.json`` and replayed, with their verdict enforced, in every
later Stage A run.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from redflag_sim.cards import Card, CardError, set_param
from redflag_sim.cards.render import format_days, format_duration
from redflag_sim.cards.schema import SEMANTICS
from redflag_sim.world.measure import evidence_rows, select_rows

if TYPE_CHECKING:
    from redflag_sim.stage_a.scenarios import Scenario
    from redflag_sim.stage_a.sweep import SweepResult, VariantOutcome

EDGE_ANSWERS = ("yes", "no", "not_sure")
SCENARIO_ANSWERS = ("agree", "disagree", "not_sure")
USER_EXAMPLE_GLOB = "user_*.json"


@dataclass(frozen=True)
class EdgeQuestion:
    id: str
    ref: str
    dimension: str
    value: Any
    text: str
    #: The semantics a "yes" (it counts) or "no" (it does not count) answer selects.
    yes_semantics: str | None
    no_semantics: str | None
    settings: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EdgeQuestion:
        return cls(**data)


@dataclass(frozen=True)
class AnswerEffect:
    card: Card
    record: dict[str, Any]
    #: The answer leaves the card unapprovable until it is resolved.
    blocking: bool = False
    #: The card changed (version bumped): Stage A must rerun before approval.
    rerun: bool = False
    user_example: dict[str, Any] | None = None


def _other(semantics: str) -> str:
    return next(s for s in SEMANTICS["days"] if s != semantics)


def _first_last(o: VariantOutcome, dimension: str, card: Card) -> tuple[datetime, datetime] | None:
    spec = card.measure_for(card.dimension(dimension)) or {}
    rows = select_rows(evidence_rows(o.vrun.run.world_dir), spec)
    if not rows:
        return None
    times = sorted(datetime.fromisoformat(r["ts"]) for r in rows)
    return times[0], times[-1]


def _question(card: Card, o: VariantOutcome, ref: str) -> EdgeQuestion | None:
    check = next((c for c in o.vrun.verdict.checks if c.ref == ref), None)
    if check is None or check.alternative is None:
        return None
    p = card.param(ref)
    if p.semantics is None:
        rolling = check.alternative
        yes = "rolling_hours" if rolling else "calendar_days"
    else:
        yes = p.semantics if check.holds else _other(p.semantics)
    span = _first_last(o, check.dimension, card)
    noun = card.dimension(check.dimension).description or check.dimension
    if span is not None:
        first, last = span
        days = (last.date() - first.date()).days + 1
        hours = (last - first).total_seconds() / 3600
        situation = (
            f"The first is on {first:%A} at {first:%H:%M} and the last on {last:%A} at {last:%H:%M}: "
            f"that is {days} calendar days, but only {format_duration(hours)} apart."
        )
    else:
        situation = f"{noun.rstrip('.')}: {o.variant.settings.get(check.dimension)}."
    text = (
        f"{situation} Should this still count as within {format_days(p.value)}?"
        + (f" (Why the limit exists: {p.why})" if p.why else "")
    )
    return EdgeQuestion(
        id=f"{ref}@{o.variant.name}", ref=ref, dimension=check.dimension,
        value=o.variant.settings.get(check.dimension), text=text,
        yes_semantics=yes, no_semantics=_other(yes), settings=dict(o.variant.settings),
    )


def edge_questions(card: Card, sweep: SweepResult | None) -> list[EdgeQuestion]:
    """One question per parameter the card leaves unsettled (first such variant in plan order)."""
    if sweep is None:
        return []
    out: dict[str, EdgeQuestion] = {}
    for o in sweep.questions:
        if o.vrun.verdict is None:
            continue
        for ref in o.ambiguous:
            if ref in out:
                continue
            q = _question(card, o, ref)
            if q is not None:
                out[ref] = q
    return list(out.values())


# ----------------------------------------------------------------------------- answers
def _bump(card: Card) -> Card:
    return replace(card, version=card.version + 1)


def answer_edge(card: Card, question: EdgeQuestion, answer: str) -> AnswerEffect:
    if answer not in EDGE_ANSWERS:
        raise ValueError(f"answer must be one of {EDGE_ANSWERS}, got {answer!r}")
    record = {"kind": "edge", "question": question.id, "answer": answer, "card_version": card.version}
    if answer == "not_sure":
        return AnswerEffect(card, record, blocking=True)
    semantics = question.yes_semantics if answer == "yes" else question.no_semantics
    edited = set_param(card, question.ref, semantics=semantics)
    record["semantics"] = semantics
    return AnswerEffect(edited, record, rerun=edited is not card)


def exclude_edge(card: Card, question: EdgeQuestion, new_range: tuple[float, float] | None = None) -> AnswerEffect:
    """Resolve a question by leaving its case out of the dimension's variation range.

    ``new_range`` must lie inside the current range and exclude the question's value.
    When the value already lies outside the range, no change is needed and the
    exclusion is only recorded.
    """
    d = card.dimension(question.dimension)
    if d.range is None:
        raise CardError(f"{card.id}: dimension {d.name!r} has no numeric range to narrow")
    lo, hi = new_range if new_range is not None else d.range
    if lo < d.range[0] or hi > d.range[1] or lo > hi:
        raise CardError(f"{card.id}: {d.name} range {[lo, hi]} must lie inside {list(d.range)}")
    if isinstance(question.value, int | float) and lo <= question.value <= hi:
        raise CardError(f"{card.id}: range {[lo, hi]} still includes {question.value}")
    record = {"kind": "edge", "question": question.id, "answer": "excluded", "range": [lo, hi],
              "card_version": card.version}
    if (lo, hi) == tuple(d.range):
        return AnswerEffect(card, record)
    dims = tuple(replace(x, range=(lo, hi)) if x.name == d.name else x for x in card.variation_dimensions)
    return AnswerEffect(_bump(replace(card, variation_dimensions=dims)), record, rerun=True)


def answer_scenario(
    card: Card,
    scenario: Scenario,
    answer: str,
    *,
    wrong_part: str | None = None,
    ref: str | None = None,
    value: Any = None,
) -> AnswerEffect:
    """Apply an Agree / Disagree / Not sure answer to a scenario.

    Disagree needs ``wrong_part``: ``"parameter"`` (with ``ref`` and the new ``value``)
    or ``"verdict"`` (this scenario should get the opposite verdict).
    """
    if answer not in SCENARIO_ANSWERS:
        raise ValueError(f"answer must be one of {SCENARIO_ANSWERS}, got {answer!r}")
    record = {"kind": "scenario", "scenario": scenario.id, "answer": answer, "card_version": card.version}
    if answer == "agree":
        return AnswerEffect(card, record)
    if answer == "not_sure":
        return AnswerEffect(card, record, blocking=True)
    if wrong_part == "parameter":
        if ref is None or value is None:
            raise ValueError("a parameter disagreement needs ref and value")
        edited = set_param(card, ref, value)
        record.update(wrong_part="parameter", ref=ref, value=value)
        return AnswerEffect(edited, record, rerun=edited is not card)
    if wrong_part == "verdict":
        if not scenario.settings:
            raise ValueError(
                "This is the main example the card is built on, so its result cannot simply be reversed. "
                "Change one of the numbers, or go back to Meaning and change what the red flag means."
            )
        expected = "silent" if scenario.expected == "fire" else "fire"
        example = {"settings": dict(scenario.settings), "expected": expected, "from_scenario": scenario.id,
                   "card_version": card.version + 1}
        record.update(wrong_part="verdict", expected=expected)
        return AnswerEffect(_bump(card), record, rerun=True, user_example=example)
    raise ValueError("a disagreement needs wrong_part='parameter' or 'verdict'")


def unresolved(questions: list[EdgeQuestion], records: list[dict[str, Any]]) -> list[EdgeQuestion]:
    """Questions whose latest answer is missing or "not sure" (these block approval)."""
    latest = {r["question"]: r["answer"] for r in records if r.get("kind") == "edge"}
    return [q for q in questions if latest.get(q.id) in (None, "not_sure")]


# ------------------------------------------------------------------- user examples
def save_user_example(card_dir: Path, example: dict[str, Any]) -> Path:
    examples = Path(card_dir) / "examples"
    examples.mkdir(parents=True, exist_ok=True)
    n = max((_number(p) for p in examples.glob(USER_EXAMPLE_GLOB)), default=0) + 1
    path = examples / f"user_{n}.json"
    with path.open("x", encoding="utf-8") as handle:  # never overwrite a saved verdict
        handle.write(json.dumps(example, indent=2, sort_keys=True))
    return path


def _number(path: Path) -> int:
    suffix = path.stem.removeprefix("user_")
    return int(suffix) if suffix.isdigit() else 0


def load_user_examples(card_dir: Path) -> list[tuple[str, dict[str, Any]]]:
    examples = Path(card_dir) / "examples"
    return [(p.stem, json.loads(p.read_text(encoding="utf-8")))
            for p in sorted(examples.glob(USER_EXAMPLE_GLOB), key=_number)]
