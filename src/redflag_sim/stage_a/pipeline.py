"""Stage A pipeline: take a card from ``conditions_approved`` to a review-ready detector.

1. The example author writes a parameterized positive and one near-miss per condition
   (retried with feedback until the set runs cleanly, up to ``example_attempts``).
   The positive is then replayed across the variant sweep (``sweep``); variants that
   do not build what was asked for are example problems, fed back the same way.
2. The detector author writes a detector; every example and every sweep variant is run
   through it. Failures (name, expected vs actual, targeted condition or parameter) go
   back to the author, up to ``detector_attempts`` times.
3. Examples and detector are installed into the card directory and ``review.md`` is
   written. A card whose detector still fails is marked ``needs_attention``.

A person then reviews ``review.md``, sets ``status: detector_approved`` and bumps
``detector_version``.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field, replace
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from redflag_sim.cards import Card, load_card, set_status
from redflag_sim.detect import DetectorResult, run_detector
from redflag_sim.stage_a.authors import (
    AuthorError,
    ExampleSet,
    Failure,
    author_detector,
    author_examples,
    install,
    run_examples,
)
from redflag_sim.stage_a.backends import AuthorBackend, as_backend, make_backend
from redflag_sim.stage_a.checks import CheckResult, background_check, overcitation_check
from redflag_sim.stage_a.examples import (
    POSITIVE,
    ExampleRun,
    check_example_set,
    expected_names,
)
from redflag_sim.stage_a.questions import (
    EdgeQuestion,
    edge_questions,
    load_user_examples,
)
from redflag_sim.stage_a.review import render_review
from redflag_sim.stage_a.scenarios import Scenario, select_scenarios
from redflag_sim.stage_a.sweep import (
    SweepResult,
    build_variants,
    explain,
    judge,
    plan_variants,
    user_variants,
)
from redflag_sim.stage_a.tools import DETECTOR_FILE, background_worlds

DETECTOR_ATTEMPTS = 3
EXAMPLE_ATTEMPTS = 2
RUNNABLE_STATUSES = ("conditions_approved", "meaning_approved", "needs_attention")
#: Marks a directory as Stage A scratch space, so a rerun may delete it.
WORK_MARKER = ".redflag-stage-a-work"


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
    detector: Path | None
    source: str
    outcomes: list[ExampleOutcome]
    #: Set when the author produced no usable detector in this attempt.
    error: str = ""
    #: The sweep, run when every example passed (None when not run).
    sweep: SweepResult | None = None
    sweep_required: bool = False
    #: Background silence and over-citation, run when every example passed.
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def failures(self) -> list[ExampleOutcome]:
        return [o for o in self.outcomes if not o.passed]

    @property
    def ok(self) -> bool:
        if self.error or self.failures or not self.checks or not all(c.passed for c in self.checks):
            return False
        if self.sweep_required:
            return self.sweep is not None and self.sweep.passed
        return True


@dataclass
class StageAResult:
    card: Card
    examples: ExampleSet
    attempts: list[Attempt] = field(default_factory=list)
    model: str = ""
    work: Path | None = None
    #: For the behavior page (set when Stage A passed).
    scenarios: list[Scenario] = field(default_factory=list)
    questions: list[EdgeQuestion] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.attempts) and self.attempts[-1].ok and not self.examples.problems

    @property
    def final_detector(self) -> Attempt | None:
        """The latest attempt that produced a detector."""
        return next((a for a in reversed(self.attempts) if a.detector is not None), None)

    @property
    def sweep(self) -> SweepResult | None:
        final = self.final_detector
        return final.sweep if final is not None else None


def evaluate(card: Card, detector: Path, runs: dict[str, ExampleRun]) -> list[ExampleOutcome]:
    """Run the detector on every example; positive first, then near-misses in condition order."""
    outcomes = []
    for name in expected_names(card):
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


def _with_variants(
    card: Card, examples: ExampleSet, work: Path, sweep: bool, card_dir: Path | None = None
) -> ExampleSet:
    """Build the sweep variants of a clean example set; their failures are example problems."""
    if not sweep or examples.problems:
        return examples
    positive = examples.runs[POSITIVE]
    if not positive.accepts_settings:
        return replace(examples, problems=[(
            "positive.py must be parameterized: define DEFAULT_SETTINGS and build(settings=None), "
            "and pass the settings to world.intervene(..., settings=...)"
        )])
    variants_dir = work / "variants"
    if variants_dir.exists():
        shutil.rmtree(variants_dir)
    planned = plan_variants(card) + user_variants(load_user_examples(card_dir) if card_dir else [])
    variants = build_variants(card, positive.script, variants_dir, variants=planned)
    problems = [
        f"positive.py with settings {{{v.variant.name}}}: "
        + (f"failed to run: {v.run.error}" if not v.run.ok else "; ".join(v.mismatches))
        for v in variants if not v.skipped and (not v.run.ok or v.mismatches)
    ]
    return replace(examples, variants=tuple(variants), problems=problems)


def _examples(
    card: Card,
    card_dir: Path,
    work: Path,
    author: AuthorBackend | None,
    *,
    reuse: bool,
    attempts: int,
    sweep: bool = True,
) -> ExampleSet:
    workspace = work / "examples_ws"
    existing = sorted((card_dir / "examples").glob("*.py"))
    if reuse and existing:
        (workspace / "examples").mkdir(parents=True, exist_ok=True)
        for script in existing:
            shutil.copyfile(script, workspace / "examples" / script.name)
        runs = run_examples(workspace)
        examples = ExampleSet(
            scripts={n: r.script for n, r in runs.items()},
            runs=runs,
            problems=check_example_set(card, runs),
        )
        examples = _with_variants(card, examples, work, sweep, card_dir)
        if not examples.problems:
            return examples
        feedback = examples.problems
    else:
        feedback = None
    if author is None:
        raise StageAError("an example author is required to write examples")
    examples = _with_variants(card, author_examples(card, workspace, author, feedback=feedback), work, sweep, card_dir)
    for _ in range(attempts - 1):
        if not examples.problems:
            break
        examples = _with_variants(
            card, author_examples(card, workspace, author, feedback=examples.problems), work, sweep, card_dir
        )
    return examples


def _prepare_work(work: Path) -> None:
    """Empty the work dir, but only if it is missing, empty or Stage A's own scratch space."""
    if work.exists() and any(work.iterdir()):
        if not (work / WORK_MARKER).is_file():
            raise StageAError(
                f"refusing to delete {work}: it is not empty and is not a Stage A work directory"
            )
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    (work / WORK_MARKER).write_text("Stage A scratch space; deleted on the next run.\n")


def _detector_attempts(
    card: Card, examples: ExampleSet, workspace: Path, author: AuthorBackend, attempts: int,
    *, sweep: bool = True, background: list[Path] | None = None,
) -> list[Attempt]:
    """Up to ``attempts`` rounds of: author writes/fixes the detector; examples, sweep and checks run."""
    background = background if background is not None else background_worlds(workspace.parent / "background")
    history: list[Attempt] = []
    failures: list[Failure] = []
    notes: list[str] = []
    for number in range(1, attempts + 1):
        try:
            detector = author_detector(card, workspace, author, failures=failures, notes=notes)
        except AuthorError as exc:
            history.append(Attempt(number, None, "", [], error=str(exc)))
            failures, notes = [], [str(exc)]
            continue
        outcomes = evaluate(card, detector, examples.runs)
        attempt = Attempt(number, detector, detector.read_text(), outcomes, sweep_required=sweep)
        if not attempt.failures:
            if sweep:
                attempt.sweep = judge(card, detector, list(examples.variants))
            attempt.checks = _checks(card, detector, attempt, background)
        history.append(attempt)
        if attempt.ok or _only_uncovered(attempt):
            break
        failures = [to_failure(card, o) for o in attempt.failures]
        if attempt.sweep is not None:
            failures += [sweep_failure(card, o) for o in attempt.sweep.detector_failures]
        notes = [line for c in attempt.checks if not c.passed for line in c.feedback]
    return history


def _only_uncovered(attempt: Attempt) -> bool:
    """The attempt fails only because the institution leaves a threshold untestable.

    No detector or example change can fix that, so another attempt would not help; the card
    needs attention (``review.md`` lists the thresholds and the variants not buildable here).
    """
    sweep = attempt.sweep
    return (
        sweep is not None and bool(sweep.uncovered) and not sweep.detector_failures
        and not sweep.example_failures and not attempt.failures and not attempt.error
        and bool(attempt.checks) and all(c.passed for c in attempt.checks)
    )


def _checks(card: Card, detector: Path, attempt: Attempt, background: list[Path]) -> list[CheckResult]:
    """Background silence on several worlds, and no over-citation where the detector should fire."""
    cases = [(o.run.name, o.run, o.result) for o in attempt.outcomes if o.run.expected == "fire"]
    if attempt.sweep is not None:
        cases += [
            (f"variant {o.variant.name}", o.vrun.run, o.result)
            for o in attempt.sweep.outcomes
            if o.status == "pass" and o.expected == "fire" and o.result is not None
        ]
    return [background_check(card, detector, background), overcitation_check(card, cases)]


def sweep_failure(card: Card, outcome) -> Failure:
    """A sweep variant the detector got wrong, by condition and parameter (never data)."""
    ref = outcome.variant.params[0] if outcome.variant.params else None
    cid = ref.partition(".")[0] if ref else None
    return Failure(
        example=f"variant {outcome.variant.name}",
        expected=outcome.expected or "",
        actual=outcome.actual or "",
        condition_id=cid,
        condition_text=card.condition(cid).text if cid else None,
        summary=explain(card, outcome),
    )


def _install(card_dir: Path, result: StageAResult) -> None:
    """Replace the card's examples and detector together, so they always match review.md."""
    for stale in (card_dir / "examples").glob("*.py"):
        stale.unlink()
    for name, script in result.examples.scripts.items():
        install(script, card_dir / "examples" / f"{name}.py")
    for name in (DETECTOR_FILE, "detector.py"):
        (card_dir / name).unlink(missing_ok=True)
    final = result.final_detector
    if final is not None and final.detector is not None:
        install(final.detector, card_dir / DETECTOR_FILE)


def run_stage_a(
    card_dir: Path | str,
    *,
    example_model: AuthorBackend | BaseChatModel | None = None,
    detector_model: AuthorBackend | BaseChatModel | None = None,
    backend: str | None = None,
    work_dir: Path | str | None = None,
    detector_attempts: int = DETECTOR_ATTEMPTS,
    example_attempts: int = EXAMPLE_ATTEMPTS,
    reuse_examples: bool = False,
    model_label: str | None = None,
    sweep: bool = True,
    passed_status: str = "conditions_approved",
    app_managed: bool = False,
) -> StageAResult:
    """Run Stage A for one card.

    Authors use the backend named by ``backend`` / REDFLAG_SIM_BACKEND (Deep Agents
    unless set); ``example_model`` / ``detector_model`` override it (a bare chat model
    runs as a Deep Agent).

    The card directory is changed only at the end: examples and detector are
    installed together, then status and review.md are written. If an author call
    raises (e.g. an API error or a failed codex run), the card directory is left
    exactly as it was.
    When the examples still have problems, the card's examples and detector are
    kept and only status (needs_attention) and review.md change.
    ``sweep=False`` skips the variant sweep (developer use with non-parameterized examples).
    ``passed_status`` is the status written when Stage A passes (the developer CLI
    keeps ``conditions_approved``). With ``app_managed=True`` the app's database owns the
    card's state: the status gate is skipped (the app checks its own state machine) and
    ``status:`` is never written here; the app writes it after committing its database.
    """
    if detector_attempts < 1 or example_attempts < 1:
        raise StageAError("detector_attempts and example_attempts must be at least 1")
    card_dir = Path(card_dir)
    card = load_card(card_dir)
    if not app_managed and card.status not in RUNNABLE_STATUSES:
        raise StageAError(
            f"{card.id} has status {card.status!r}; Stage A needs one of {RUNNABLE_STATUSES}"
        )
    work = Path(work_dir) if work_dir is not None else Path("runtime") / "stage_a" / card.id
    _prepare_work(work)
    default = make_backend(backend) if example_model is None or detector_model is None else None
    example_author = as_backend(example_model) if example_model is not None else default
    detector_author = as_backend(detector_model) if detector_model is not None else default

    examples = _examples(
        card, card_dir, work, example_author, reuse=reuse_examples, attempts=example_attempts,
        sweep=sweep,
    )
    label = model_label or detector_author.label
    result = StageAResult(card=card, examples=examples, model=label, work=work)
    if not examples.problems:
        result.attempts = _detector_attempts(
            card, examples, work / "detector_ws", detector_author, detector_attempts, sweep=sweep
        )
    if result.passed:  # everything that can still fail runs before the card directory changes
        result.scenarios = select_scenarios(card, result)
        result.questions = edge_questions(card, result.sweep)
    review = render_review(result)
    if not examples.problems:
        _install(card_dir, result)
    if not app_managed:
        status = passed_status if result.passed else "needs_attention"
        if status != card.status:
            result.card = set_status(card_dir, status)
            review = render_review(result)
    (card_dir / "review.md").write_text(review, encoding="utf-8")
    return result
