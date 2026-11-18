"""The generator agent and its repair loop: one slot in, an accepted episode or a recorded failure out.

Each attempt is one agent turn in the slot's workspace. During the turn the agent may
call ``run_episode`` as often as it likes: it builds, checks invariants, measures each
flag and applies the card's oracle, and reveals nothing about detectors. **Detectors
run only after the turn ends**, once per attempt, through ``accept.accept_episode``.
Its generator-safe feedback (fixed vocabulary plus card text) becomes part of the next
attempt's message and ``feedback.md``. So the generator gets at most ``MAX_ATTEMPTS``
coarse detector signals per slot.

Isolation:

- The workspace holds only ``slot.json``, the slot flags' card YAML, earlier feedback
  and the agent's own files. Stray files are removed before every attempt (Deep Agents
  has no delete tool).
- The pipeline's own build and acceptance files live in ``run_dir``, outside the
  workspace, so the agent can't read them (Codex denies reads outside the workspace,
  and the Deep Agents filesystem is rooted at it).
"""

from __future__ import annotations

import json
import shutil
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel

from redflag_sim.cards import Card, dump_card_text
from redflag_sim.playbooks import compose, with_guidance
from redflag_sim.stage_a.authors import world_api
from redflag_sim.stage_a.backends import AuthorBackend, as_backend
from redflag_sim.stage_b.accept import (
    ACCEPTED,
    FAILED,
    MASKED,
    QUARANTINED,
    REPAIRABLE,
    AcceptResult,
    ApprovedDetector,
    accept_episode,
)
from redflag_sim.stage_b.episode import run_episode
from redflag_sim.stage_b.spec import Slot
from redflag_sim.stage_b.tools import (
    CARDS_DIR,
    FEEDBACK_FILE,
    PROFILE_FILE,
    SCRIPT_FILE,
    SLOT_FILE,
)
from redflag_sim.world.institution import Profile

PROMPTS = Path(__file__).with_name("prompts")
MAX_ATTEMPTS = 3
#: What survives between attempts; everything else in the workspace is removed.
KEEP = frozenset({SLOT_FILE, CARDS_DIR, SCRIPT_FILE, FEEDBACK_FILE, PROFILE_FILE})
NO_SCRIPT = f"No {SCRIPT_FILE} was written in the workspace root. Write it and check it with run_episode."


def system_prompt(institution: Profile | None = None) -> str:
    text = (PROMPTS / "generator.md").read_text(encoding="utf-8")
    return text.replace("{world_api}", world_api(institution))


@dataclass(frozen=True)
class AttemptRecord:
    number: int
    status: str
    feedback: tuple[str, ...]
    #: Internal acceptance record (detector outcomes, rule results); never shown to the generator.
    record: dict[str, Any] = field(default_factory=dict)
    reply: str = ""


@dataclass(frozen=True)
class SlotOutcome:
    slot: Slot
    status: str  # accepted | masked | quarantined | failed
    attempts: tuple[AttemptRecord, ...]
    result: AcceptResult | None = None
    #: The accepted script, copied out of the workspace into ``run_dir``.
    script: Path | None = None
    #: Why the slot failed or was quarantined (the last feedback).
    reasons: tuple[str, ...] = ()
    #: Oracle-fire / detector-silent disagreements per flag, across the attempts.
    disagreements: dict[str, int] = field(default_factory=dict)

    @property
    def accepted(self) -> bool:
        return self.status in (ACCEPTED, MASKED)


def prepare_workspace(
    workspace: Path, slot: Slot, cards: Mapping[str, Card], institution: Profile | None = None
) -> None:
    """Write the slot spec, the slot flags' cards (YAML only) and the run's profile into the workspace."""
    if institution is not None:
        (workspace / PROFILE_FILE).write_text(json.dumps(institution.to_dict(), sort_keys=True), encoding="utf-8")
    (workspace / CARDS_DIR).mkdir(parents=True, exist_ok=True)
    (workspace / SLOT_FILE).write_text(json.dumps(slot.to_dict(), indent=2), encoding="utf-8")
    for flag_id in slot.flag_ids:
        (workspace / CARDS_DIR / f"{flag_id}.yaml").write_text(dump_card_text(cards[flag_id]), encoding="utf-8")


def remove_stray_files(workspace: Path, slot: Slot) -> None:
    """Keep only the slot, its cards, the script and the feedback (and only the slot's card files)."""
    for path in sorted(workspace.iterdir()):
        if path.name in KEEP and path.name != CARDS_DIR:
            continue
        if path.name == CARDS_DIR and path.is_dir():
            allowed = {f"{f}.yaml" for f in slot.flag_ids}
            for inner in sorted(path.iterdir()):
                if inner.name in allowed:
                    continue
                if inner.is_dir() and not inner.is_symlink():
                    shutil.rmtree(inner)
                else:
                    inner.unlink()
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def generator_message(slot: Slot, cards: Mapping[str, Card], feedback: Sequence[str] = (), attempt: int = 1) -> str:
    lines = [f"Slot {slot.slot_id} (also in slot.json):", "", "```json", json.dumps(slot.to_dict(), indent=2), "```"]
    for flag_id in slot.flag_ids:
        lines += ["", f"Card `{flag_id}` (also in cards/{flag_id}.yaml):", "", "```yaml",
                  dump_card_text(cards[flag_id]).rstrip(), "```"]
    if feedback:
        intro = (f"This is attempt {attempt} of {MAX_ATTEMPTS}. The checks found these problems with your "
                 f"last episode (also in {FEEDBACK_FILE}). Fix every one in {SCRIPT_FILE}:")
        lines += ["", intro, ""]
        lines += [f"- {item}" for item in feedback]
    else:
        lines += ["", f"Write {SCRIPT_FILE} for this slot and check it with run_episode."]
    # Generator fragments only (R56), from the playbooks of the slot flags' types.
    tags = tuple(dict.fromkeys(t for f in slot.flag_ids for t in cards[f].tags))
    return with_guidance("\n".join(lines), compose(tags).generator_guidance())


def generate_episode(
    slot: Slot,
    approved: Sequence[ApprovedDetector],
    workspace: Path,
    author: AuthorBackend | BaseChatModel,
    *,
    run_dir: Path | None = None,
    max_attempts: int = MAX_ATTEMPTS,
    institution: Profile | None = None,
) -> SlotOutcome:
    """Turn a slot into an accepted (or masked) episode, a quarantine or a failure, in at most ``max_attempts``.

    ``institution`` is the run's profile (resolved once per run); None resolves the active one.
    """
    by_id = {d.flag_id: d for d in approved}
    cards = {f: by_id[f].card for f in slot.flag_ids}
    run_dir = run_dir or workspace.parent / f".{workspace.name}.pipeline"
    if run_dir.resolve().is_relative_to(workspace.resolve()):
        raise ValueError("run_dir must be outside the generator's workspace")
    workspace.mkdir(parents=True, exist_ok=True)
    prepare_workspace(workspace, slot, cards, institution)
    backend = as_backend(author)
    prompt = system_prompt(institution)
    feedback: list[str] = []
    disagreements: Counter[str] = Counter()
    attempts: list[AttemptRecord] = []
    result: AcceptResult | None = None
    for number in range(1, max_attempts + 1):
        remove_stray_files(workspace, slot)
        feedback_file = workspace / FEEDBACK_FILE
        if feedback:
            feedback_file.write_text("\n".join(f"- {f}" for f in feedback) + "\n", encoding="utf-8")
        else:
            feedback_file.unlink(missing_ok=True)
        reply = backend.run(system_prompt=prompt, message=generator_message(slot, cards, feedback, number),
                            workspace=workspace, tools=["run_episode"])
        attempt_dir = run_dir / f"attempt_{number}"
        script = workspace / SCRIPT_FILE
        if not script.is_file():
            last = number >= max_attempts
            result = AcceptResult(FAILED if last else REPAIRABLE, (NO_SCRIPT,), record={"attempt": number})
        else:
            attempt_dir.mkdir(parents=True, exist_ok=True)
            frozen = attempt_dir / SCRIPT_FILE
            shutil.copyfile(script, frozen)  # the agent can't change what is judged
            report = run_episode(frozen, slot, cards, attempt_dir / "build", institution=institution)
            result = accept_episode(report, approved, attempt=number, max_attempts=max_attempts,
                                    prior_disagreements=disagreements, work_dir=attempt_dir / "accept")
        disagreements.update(result.disagreements)
        attempts.append(AttemptRecord(number, result.status, result.feedback, result.record, reply))
        if result.accepted:
            final = run_dir / SCRIPT_FILE
            shutil.copyfile(attempt_dir / SCRIPT_FILE, final)
            return SlotOutcome(slot, result.status, tuple(attempts), result, final, (), dict(disagreements))
        if result.status in (QUARANTINED, FAILED):
            break
        feedback = list(result.feedback)
    assert result is not None
    status = QUARANTINED if result.status == QUARANTINED else FAILED
    return SlotOutcome(slot, status, tuple(attempts), result, None, result.feedback, dict(disagreements))
