"""Stage A authors: LLM agents that write examples and detectors.

Isolation is enforced by what each author receives and can reach:

- Each author works in its own workspace, never the card directory. Under the Codex
  backend a permission profile also denies reads outside the workspace (see
  ``backends``); under Deep Agents the filesystem tools are rooted at the workspace.
- The example author gets the card and the world API reference.
- The detector author gets the card plus the names, expected outcomes and target
  conditions of failed examples, never their contents.
- Each gets only its own role's playbook guidance for the card's tags (``playbooks``).

Code runs only through our sandbox, via the tools in ``tools``.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from redflag_sim.cards import Card, dump_card_text
from redflag_sim.institution_runtime import active_profile
from redflag_sim.playbooks import compose, with_guidance
from redflag_sim.stage_a.backends import AuthorBackend, as_backend
from redflag_sim.stage_a.examples import (
    ExampleRun,
    check_example_set,
    expected_names,
    near_miss_name,
    run_example,
)
from redflag_sim.stage_a.tools import (
    BACKGROUND_DIR,
    DETECTOR_FILE,
    ensure_background,
    runs_dir,
)
from redflag_sim.world.institution import Profile, prompt_text

PROMPTS = Path(__file__).with_name("prompts")


class AuthorError(RuntimeError):
    """An author finished without producing usable output."""


def world_api(institution: Profile | None = None) -> str:
    """The world API reference with this institution's profile filled in (R76).

    Only example authors and the generator get it; detector authors never do.
    """
    profile = institution if institution is not None else active_profile()
    return _prompt("world_api.md").replace("{institution}", prompt_text(profile))


def _prompt(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


def _prepare_workspace(workspace: Path, card: Card) -> None:
    """Create the workspace (kept across attempts so authors can fix their own files)."""
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "card.yaml").write_text(dump_card_text(card), encoding="utf-8")


# --------------------------------------------------------------------------- examples
@dataclass(frozen=True)
class ExampleSet:
    scripts: dict[str, Path]
    runs: dict[str, ExampleRun]
    problems: list[str]
    reply: str = ""
    #: Sweep variants of the positive (``sweep.VariantRun``), built once the set is clean.
    variants: tuple = ()


def example_author_message(card: Card, feedback: list[str] | None = None) -> str:
    names = ", ".join(f"examples/{n}.py" for n in expected_names(card))
    targets = []
    for c in card.conditions:
        also = card.dependents(c.id)
        allowed = f"; {', '.join(also)} may also fail because they depend on {c.id}" if also else ""
        others = [o.id for o in card.conditions if o.id != c.id and o.id not in also]
        keep = f"; keep {', '.join(others)} true" if others else ""
        targets.append(f"- {near_miss_name(c.id)}: break {c.id}{allowed}{keep}")
    parts = [
        f"Card `{card.id}` (also in card.yaml):\n\n```yaml\n{dump_card_text(card)}```",
        f"Write: {names}.",
        "Near-miss targets:\n" + "\n".join(targets),
    ]
    if feedback:
        parts.append(
            "Your previous examples had these problems. Fix them:\n"
            + "\n".join(f"- {item}" for item in feedback)
        )
    return with_guidance("\n\n".join(parts), compose(card.tags).example_author_guidance())


def run_examples(workspace: Path) -> dict[str, ExampleRun]:
    """Run every example script in the workspace (results under ``.runs/``)."""
    return {
        script.stem: run_example(script, runs_dir(workspace) / script.stem)
        for script in sorted((workspace / "examples").glob("*.py"))
    }


def author_examples(
    card: Card,
    workspace: Path,
    author: AuthorBackend | BaseChatModel,
    *,
    feedback: list[str] | None = None,
) -> ExampleSet:
    """Have the example author write (or fix) the examples, then run and check them."""
    _prepare_workspace(workspace, card)
    (workspace / "examples").mkdir(exist_ok=True)

    system_prompt = _prompt("example_author.md").replace("{world_api}", world_api())
    reply = as_backend(author).run(
        system_prompt=system_prompt,
        message=example_author_message(card, feedback),
        workspace=workspace,
        tools=["run_example"],
    )

    runs = run_examples(workspace)
    scripts = {name: run.script for name, run in runs.items()}
    return ExampleSet(scripts=scripts, runs=runs, problems=check_example_set(card, runs), reply=reply)


# --------------------------------------------------------------------------- detector
@dataclass(frozen=True)
class Failure:
    """What the detector author may learn about a failed example."""

    example: str
    expected: str  # "fire" | "silent"
    actual: str  # "fired" | "silent" | "error" | "fired without citing evidence"
    condition_id: str | None = None
    condition_text: str | None = None
    detail: str = ""
    #: Full description, used instead of the example phrasing (sweep variants).
    summary: str = ""

    def describe(self) -> str:
        if self.summary:
            return self.summary
        target = (
            f"near-miss that breaks {self.condition_id} ({self.condition_text})"
            if self.condition_id
            else "positive example where every condition holds"
        )
        line = f"{self.example}: {target}; expected {self.expected}, got {self.actual}"
        return f"{line}. {self.detail}" if self.detail else line


def detector_author_message(
    card: Card, failures: list[Failure] | None = None, notes: list[str] | None = None
) -> str:
    """The detector author's input: the card, plus verdicts (never data) from the last attempt."""
    parts = [f"Card `{card.id}` (also in card.yaml):\n\n```yaml\n{dump_card_text(card)}```"]
    if failures:
        parts.append(
            "Your current detector failed these examples. Fix it:\n"
            + "\n".join(f"- {f.describe()}" for f in failures)
        )
    if notes:
        parts.append("Problems with your last attempt:\n" + "\n".join(f"- {n}" for n in notes))
    if not failures and not notes:
        parts.append("Write the detector.")
    return with_guidance("\n\n".join(parts), compose(card.tags).detector_author_guidance())


def find_detector(workspace: Path) -> Path:
    detector = workspace / DETECTOR_FILE
    if not detector.is_file():
        raise AuthorError(f"no {DETECTOR_FILE} was written; Stage A accepts SQL detectors only")
    return detector


def _remove_stray_files(workspace: Path) -> None:
    """Keep only card.yaml, detector.sql and the background world (Deep Agents has no delete tool)."""
    keep = {"card.yaml", DETECTOR_FILE}
    for path in sorted(workspace.iterdir()):
        if path.name in keep or path.name == BACKGROUND_DIR:
            continue
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()


def author_detector(
    card: Card,
    workspace: Path,
    author: AuthorBackend | BaseChatModel,
    *,
    failures: list[Failure] | None = None,
    notes: list[str] | None = None,
) -> Path:
    """Have the detector author write (or fix) the detector; returns its path.

    Raises AuthorError when the author finishes without writing ``detector.sql``.
    """
    _prepare_workspace(workspace, card)
    _remove_stray_files(workspace)
    ensure_background(workspace)
    as_backend(author).run(
        system_prompt=_prompt("detector_author.md"),
        message=detector_author_message(card, failures, notes),
        workspace=workspace,
        tools=["check_detector"],
    )
    return find_detector(workspace)


def install(src: Path, dst: Path) -> None:
    """Copy an author's output into the card directory."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
