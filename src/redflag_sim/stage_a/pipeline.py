"""Stage A pipeline: take a card from ``conditions_approved`` to a review-ready detector.

1. The example author writes a positive and one near-miss per condition (retried with
   feedback until the set runs cleanly, up to ``example_attempts``).
2. The detector author writes a detector; every example is run through it. Failures
   (name, expected vs actual, targeted condition) go back to the author, up to
   ``detector_attempts`` times.
3. Examples and detector are installed into the card directory and ``review.md`` is
   written. A card whose detector still fails is marked ``needs_attention``.

A person then reviews ``review.md``, sets ``status: detector_approved`` and bumps
``detector_version``.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from redflag_sim.cards import Card, load_card, set_status
from redflag_sim.detect import DetectorResult, run_detector
from redflag_sim.stage_a.authors import (
    DETECTOR_FILES,
    ExampleSet,
    Failure,
    author_detector,
    author_examples,
    install,
    make_model,
    model_name,
    run_examples,
)
from redflag_sim.stage_a.examples import POSITIVE, ExampleRun, check_example_set
from redflag_sim.stage_a.review import write_review

DETECTOR_ATTEMPTS = 3
EXAMPLE_ATTEMPTS = 2
RUNNABLE_STATUSES = ("conditions_approved", "needs_attention")


class StageAError(RuntimeError):
    pass


@dataclass(frozen=True)
class ExampleOutcome:
    run: ExampleRun
    result: DetectorResult

    @property
    def actual(self) -> str:
        if not self.result.ok:
            return "error"
        if self.result.fired and self.run.expected == "fire" and not self.result.covers_evidence:
            return "fired without citing evidence"
        return "fired" if self.result.fired else "silent"

    @property
    def passed(self) -> bool:
        wanted = "fired" if self.run.expected == "fire" else "silent"
        return self.actual == wanted


@dataclass
class Attempt:
    number: int
    detector: Path
    source: str
    outcomes: list[ExampleOutcome]

    @property
    def failures(self) -> list[ExampleOutcome]:
        return [o for o in self.outcomes if not o.passed]


@dataclass
class StageAResult:
    card: Card
    examples: ExampleSet
    attempts: list[Attempt] = field(default_factory=list)
    model: str = ""

    @property
    def passed(self) -> bool:
        return bool(self.attempts) and not self.attempts[-1].failures and not self.examples.problems


def evaluate(card: Card, detector: Path, runs: dict[str, ExampleRun]) -> list[ExampleOutcome]:
    """Run the detector on every example; positive first, then near-misses in condition order."""
    order = [POSITIVE, *(f"near_miss_{c.id}" for c in card.conditions)]
    outcomes = []
    for name in order:
        run = runs[name]
        result = run_detector(
            detector,
            run.observable_dir,
            flag_id=card.id,
            evidence_txn_ids=list(run.evidence_txn_ids) if run.expected == "fire" else None,
        )
        outcomes.append(ExampleOutcome(run=run, result=result))
    return outcomes


def to_failure(card: Card, outcome: ExampleOutcome) -> Failure:
    """What the detector author is told about a failed example: no data, only the verdict."""
    run, result = outcome.run, outcome.result
    if not result.ok:
        detail = f"The detector raised an error: {result.error}"
    elif outcome.actual == "fired without citing evidence":
        detail = "It fired, but its txn_ids did not include all the transactions that make the red flag true."
    else:
        detail = f"{len(result.hits)} hit(s)."
    return Failure(
        example=run.name,
        expected=run.expected or "",
        actual=outcome.actual,
        condition_id=run.breaks,
        condition_text=card.condition(run.breaks).text if run.breaks else None,
        detail=detail,
    )


def _examples(
    card: Card,
    card_dir: Path,
    work: Path,
    model: BaseChatModel | None,
    *,
    reuse: bool,
    attempts: int,
) -> ExampleSet:
    workspace = work / "examples_ws"
    existing = sorted((card_dir / "examples").glob("*.py"))
    if reuse and existing:
        (workspace / "examples").mkdir(parents=True, exist_ok=True)
        for script in existing:
            shutil.copyfile(script, workspace / "examples" / script.name)
        runs = run_examples(workspace, work / "examples_ws_runs")
        examples = ExampleSet(
            scripts={n: r.script for n, r in runs.items()},
            runs=runs,
            problems=check_example_set(card, runs),
        )
        if not examples.problems:
            return examples
        feedback = examples.problems
    else:
        feedback = None
    if model is None:
        raise StageAError("an example model is required to write examples")
    examples = author_examples(card, workspace, model, feedback=feedback)
    for _ in range(attempts - 1):
        if not examples.problems:
            break
        examples = author_examples(card, workspace, model, feedback=examples.problems)
    return examples


def run_stage_a(
    card_dir: Path | str,
    *,
    example_model: BaseChatModel | None = None,
    detector_model: BaseChatModel | None = None,
    work_dir: Path | str | None = None,
    detector_attempts: int = DETECTOR_ATTEMPTS,
    example_attempts: int = EXAMPLE_ATTEMPTS,
    reuse_examples: bool = False,
    model_label: str | None = None,
) -> StageAResult:
    card_dir = Path(card_dir)
    card = load_card(card_dir)
    if card.status not in RUNNABLE_STATUSES:
        raise StageAError(
            f"{card.id} has status {card.status!r}; Stage A needs one of {RUNNABLE_STATUSES}"
        )
    work = Path(work_dir) if work_dir is not None else Path("runtime") / "stage_a" / card.id
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    needs_model = example_model is None or detector_model is None
    default_model = make_model() if needs_model else None
    example_model = example_model or default_model
    detector_model = detector_model or default_model

    examples = _examples(
        card, card_dir, work, example_model, reuse=reuse_examples, attempts=example_attempts
    )
    result = StageAResult(card=card, examples=examples, model=model_label or model_name())
    if examples.scripts:
        for stale in (card_dir / "examples").glob("*.py"):
            stale.unlink()
        for name, script in examples.scripts.items():
            install(script, card_dir / "examples" / f"{name}.py")

    if not examples.problems:
        failures: list[Failure] = []
        for number in range(1, detector_attempts + 1):
            detector = author_detector(card, work / "detector_ws", detector_model, failures=failures)
            outcomes = evaluate(card, detector, examples.runs)
            result.attempts.append(Attempt(number, detector, detector.read_text(), outcomes))
            failures = [to_failure(card, o) for o in outcomes if not o.passed]
            if not failures:
                break
        final = result.attempts[-1].detector
        for name in DETECTOR_FILES:
            (card_dir / name).unlink(missing_ok=True)
        install(final, card_dir / final.name)

    status = "conditions_approved" if result.passed else "needs_attention"
    if status != card.status:
        result.card = set_status(card_dir, status)
    write_review(result, card_dir / "review.md")
    return result
