"""Stage A authors: Deep Agents that write examples and detectors.

Isolation is enforced by what each author receives:

- Each author works in its own workspace (a ``FilesystemBackend`` in virtual mode),
  never the card directory, so the detector author cannot read examples.
- The example author gets the card and the world API reference.
- The detector author gets the card plus the names, expected outcomes and target
  conditions of failed examples, never their contents.

Code runs only through our sandbox, exposed as narrow tools (``run_example``,
``check_detector``) instead of a shell.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool

from redflag_sim.cards import Card, dump_card_text
from redflag_sim.detect import run_detector
from redflag_sim.stage_a.examples import (
    ExampleRun,
    check_example_set,
    expected_names,
    near_miss_name,
    run_example,
)
from redflag_sim.world import World
from redflag_sim.world.export import export

PROMPTS = Path(__file__).with_name("prompts")
MODEL_ENV = "REDFLAG_SIM_MODEL"
#: Default OpenAI model; override with REDFLAG_SIM_MODEL.
DEFAULT_MODEL = "gpt-6.1-sol"
#: Stage A accepts SQL detectors only: a .py detector could read host files (the
#: sandbox is not an OS-level boundary), which would break detector/example isolation.
DETECTOR_FILE = "detector.sql"
#: Upper bounds on one author call: agent steps, and seconds and retries per model request.
AGENT_RECURSION_LIMIT = 150
MODEL_TIMEOUT_S = 300
MODEL_MAX_RETRIES = 2


class AuthorError(RuntimeError):
    """An author finished without producing usable output."""


def model_name() -> str:
    return os.environ.get(MODEL_ENV) or DEFAULT_MODEL


def make_model() -> BaseChatModel:
    """The frontier OpenAI chat model. The key is read from OPENAI_API_KEY by the client."""
    from langchain_openai import ChatOpenAI

    if not os.environ.get("OPENAI_API_KEY"):
        raise AuthorError("OPENAI_API_KEY is not set")
    # Reasoning models accept function tools only on the Responses API.
    return ChatOpenAI(
        model=model_name(),
        use_responses_api=True,
        timeout=MODEL_TIMEOUT_S,
        max_retries=MODEL_MAX_RETRIES,
    )


def _prompt(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


def _prepare_workspace(workspace: Path, card: Card) -> None:
    """Create the workspace (kept across attempts so authors can fix their own files)."""
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "card.yaml").write_text(dump_card_text(card), encoding="utf-8")


def _invoke(model: BaseChatModel, system_prompt: str, tools: list[BaseTool], workspace: Path, message: str) -> str:
    agent = create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
        backend=FilesystemBackend(root_dir=workspace, virtual_mode=True),
    )
    state = agent.invoke(
        {"messages": [{"role": "user", "content": message}]},
        config={"recursion_limit": AGENT_RECURSION_LIMIT},
    )
    return state["messages"][-1].text


# --------------------------------------------------------------------------- examples
@dataclass(frozen=True)
class ExampleSet:
    scripts: dict[str, Path]
    runs: dict[str, ExampleRun]
    problems: list[str]
    reply: str = ""


def format_example_run(run: ExampleRun) -> str:
    if not run.ok:
        return f"ERROR in {run.name}.py:\n{run.error}"
    return (
        f"OK {run.name}.py: EXPECTED={run.expected!r}, BREAKS={run.breaks!r}, "
        f"{len(run.evidence_txn_ids)} evidence transactions"
    )


def example_author_message(card: Card, feedback: list[str] | None = None) -> str:
    names = ", ".join(f"/examples/{n}.py" for n in expected_names(card))
    targets = []
    for c in card.conditions:
        also = card.dependents(c.id)
        allowed = f"; {', '.join(also)} may also fail because they depend on {c.id}" if also else ""
        others = [o.id for o in card.conditions if o.id != c.id and o.id not in also]
        keep = f"; keep {', '.join(others)} true" if others else ""
        targets.append(f"- {near_miss_name(c.id)}: break {c.id}{allowed}{keep}")
    parts = [
        f"Card `{card.id}` (also at /card.yaml):\n\n```yaml\n{dump_card_text(card)}```",
        f"Write: {names}.",
        "Near-miss targets:\n" + "\n".join(targets),
    ]
    if feedback:
        parts.append(
            "Your previous examples had these problems. Fix them:\n"
            + "\n".join(f"- {item}" for item in feedback)
        )
    return "\n\n".join(parts)


def run_examples(workspace: Path, runs_dir: Path) -> dict[str, ExampleRun]:
    return {
        script.stem: run_example(script, runs_dir / script.stem)
        for script in sorted((workspace / "examples").glob("*.py"))
    }


def author_examples(
    card: Card,
    workspace: Path,
    model: BaseChatModel,
    *,
    feedback: list[str] | None = None,
) -> ExampleSet:
    """Have the example author write (or fix) the examples, then run and check them."""
    _prepare_workspace(workspace, card)
    (workspace / "examples").mkdir(exist_ok=True)
    runs_dir = workspace.parent / f"{workspace.name}_runs"

    @tool("run_example")
    def run_example_tool(name: str) -> str:
        """Run /examples/<name>.py (e.g. name="positive") and report errors or its declared outcome."""
        script = workspace / "examples" / f"{Path(name).stem}.py"
        if not script.is_file():
            return f"ERROR: /examples/{Path(name).stem}.py does not exist"
        try:
            return format_example_run(run_example(script, runs_dir / script.stem))
        except Exception as exc:  # noqa: BLE001 -- report to the model instead of aborting the agent run
            return f"ERROR running {script.name}: {type(exc).__name__}: {exc}"

    system_prompt = _prompt("example_author.md").replace("{world_api}", _prompt("world_api.md"))
    reply = _invoke(model, system_prompt, [run_example_tool], workspace, example_author_message(card, feedback))

    runs = run_examples(workspace, runs_dir)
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

    def describe(self) -> str:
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
    parts = [f"Card `{card.id}` (also at /card.yaml):\n\n```yaml\n{dump_card_text(card)}```"]
    if failures:
        parts.append(
            "Your current detector failed these examples. Fix it:\n"
            + "\n".join(f"- {f.describe()}" for f in failures)
        )
    if notes:
        parts.append("Problems with your last attempt:\n" + "\n".join(f"- {n}" for n in notes))
    if not failures and not notes:
        parts.append("Write the detector.")
    return "\n\n".join(parts)


def background_world(out_dir: Path, seed: int = 20260930) -> Path:
    """Ordinary activity only (no interventions), for smoke-testing a detector."""
    world = World(seed=seed)
    for i, occupation in enumerate(("nurse", "teacher", "electrician", "accountant", "chef", "driver")):
        customer = world.add_customer(occupation=occupation, onboarded="2025-01-01")
        world.open_account(customer, opened="2025-01-02", opening_balance=2_500 + 500 * i)
        world.apply_normal_model(customer, start="2025-02-01", end="2025-07-31")
    return export(world, out_dir).observable_dir


def find_detector(workspace: Path) -> Path:
    detector = workspace / DETECTOR_FILE
    if not detector.is_file():
        raise AuthorError(f"no /{DETECTOR_FILE} was written; Stage A accepts SQL detectors only")
    return detector


def _remove_stray_files(workspace: Path) -> None:
    """Delete anything but card.yaml and detector.sql (the agent has no delete tool)."""
    for path in workspace.rglob("*"):
        if path.is_file() and path.relative_to(workspace).as_posix() not in {"card.yaml", DETECTOR_FILE}:
            path.unlink()


def author_detector(
    card: Card,
    workspace: Path,
    model: BaseChatModel,
    *,
    failures: list[Failure] | None = None,
    notes: list[str] | None = None,
) -> Path:
    """Have the detector author write (or fix) the detector; returns its path.

    Raises AuthorError when the author finishes without writing ``detector.sql``.
    """
    _prepare_workspace(workspace, card)
    _remove_stray_files(workspace)
    background = workspace.parent / f"{workspace.name}_background"
    if not background.exists():
        background_world(background)
    background_observable = background / "observable"

    @tool
    def check_detector() -> str:
        """Run /detector.sql on a sample of ordinary bank activity."""
        try:
            detector = find_detector(workspace)
            result = run_detector(detector, background_observable, flag_id=card.id)
        except Exception as exc:  # noqa: BLE001 -- report to the model instead of aborting the agent run
            return f"ERROR: {type(exc).__name__}: {exc}"
        if not result.ok:
            return f"ERROR running {detector.name}:\n{result.error}"
        return f"OK: {detector.name} ran; {len(result.hits)} hit(s) on ordinary activity."

    message = detector_author_message(card, failures, notes)
    _invoke(model, _prompt("detector_author.md"), [check_detector], workspace, message)
    return find_detector(workspace)


def install(src: Path, dst: Path) -> None:
    """Copy an author's output into the card directory."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
