"""Composable per-type playbooks (R52, R55, R56; plan 2026-11-11-002, Unit 3).

Each taxonomy tag that has a playbook owns a directory ``playbooks/<tag>/`` with:

- ``playbook.yaml``: the observable tables and fields it needs, default timeframe phases,
  intake question templates and the scenario display kind;
- one guidance fragment per agent role: ``card_author.md``, ``example_author.md``,
  ``detector_author.md`` and ``generator.md``.

``compose(tags)`` loads the playbooks for a red flag's tags (primary first; tags without a
playbook yet are skipped) and merges them: questions deduplicated by key (first wins),
the longest weeks per timeframe phase, displays primary first. A playbook's version is a
hash of every file in its directory.

Isolation: each role reads only its own fragments, through its own accessor. There is no
accessor that returns every fragment. Playbooks are internal: tags, types and playbook
names never reach the user.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).parent
ROLES = ("card_author", "example_author", "detector_author", "generator")
DISPLAYS = ("table", "before_after", "peers", "shared", "flow", "timeline", "watchlist")
HEADING = "Guidance for this kind of red flag (general to the type, not to this card):"


class PlaybookError(ValueError):
    """A playbook directory is malformed."""


@dataclass(frozen=True)
class Question:
    key: str
    text: str
    #: Where the answer goes, e.g. a card parameter kind or a profile pick (used from Unit 8 on).
    maps_to: str = ""


@dataclass(frozen=True)
class Playbook:
    tag: str
    version: str
    tables: tuple[str, ...]
    fields: tuple[str, ...]
    timeframe: tuple[tuple[str, int], ...]
    questions: tuple[Question, ...]
    display: str
    fragments: dict[str, str] = field(repr=False, default_factory=dict)


def version(directory: Path) -> str:
    """A content hash over the playbook's own files (names and bytes); hidden files are ignored."""
    digest = hashlib.sha256()
    files = (p for p in directory.rglob("*")
             if p.is_file() and not any(part.startswith(".") for part in p.relative_to(directory).parts))
    for path in sorted(files):
        digest.update(path.relative_to(directory).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def available(root: Path | None = None) -> list[str]:
    root = root or ROOT
    return sorted(p.name for p in root.iterdir() if (p / "playbook.yaml").is_file())


def load(tag: str, root: Path | None = None) -> Playbook:
    directory = (root or ROOT) / tag
    try:
        data = yaml.safe_load((directory / "playbook.yaml").read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        raise PlaybookError(f"no playbook for {tag}") from None
    if not isinstance(data, dict) or str(data.get("tag")) != tag:
        raise PlaybookError(f"{tag}: playbook.yaml must be a mapping with tag: {tag}")
    display = str(data.get("display", "table"))
    if display not in DISPLAYS:
        raise PlaybookError(f"{tag}: unknown display {display!r}")
    timeframe = []
    for phase in data.get("timeframe") or []:
        weeks = phase.get("weeks") if isinstance(phase, dict) else None
        if not isinstance(weeks, int) or weeks < 1 or not phase.get("phase"):
            raise PlaybookError(f"{tag}: each timeframe phase needs a name and whole weeks >= 1")
        timeframe.append((str(phase["phase"]), weeks))
    questions = []
    for q in data.get("questions") or []:
        if not isinstance(q, dict) or not q.get("key") or not q.get("text"):
            raise PlaybookError(f"{tag}: each question needs a key and text")
        questions.append(Question(str(q["key"]), str(q["text"]), str(q.get("maps_to", ""))))
    fragments = {}
    for role in ROLES:
        path = directory / f"{role}.md"
        fragments[role] = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    return Playbook(tag, version(directory), tuple(map(str, data.get("tables") or [])),
                    tuple(map(str, data.get("fields") or [])), tuple(timeframe), tuple(questions), display,
                    fragments)


@dataclass(frozen=True)
class PlaybookSet:
    """The composed playbooks for one red flag. Read fragments only through the role accessors."""

    playbooks: tuple[Playbook, ...] = ()

    @property
    def tags(self) -> tuple[str, ...]:
        return tuple(p.tag for p in self.playbooks)

    @property
    def versions(self) -> dict[str, str]:
        return {p.tag: p.version for p in self.playbooks}

    @property
    def tables(self) -> tuple[str, ...]:
        return _unique(t for p in self.playbooks for t in p.tables)

    @property
    def fields(self) -> tuple[str, ...]:
        return _unique(f for p in self.playbooks for f in p.fields)

    @property
    def questions(self) -> tuple[Question, ...]:
        seen: dict[str, Question] = {}
        for p in self.playbooks:
            for q in p.questions:
                seen.setdefault(q.key, q)
        return tuple(seen.values())

    @property
    def timeframe(self) -> tuple[tuple[str, int], ...]:
        weeks: dict[str, int] = {}
        for p in self.playbooks:
            for name, w in p.timeframe:
                weeks[name] = max(w, weeks.get(name, 0))
        return tuple(weeks.items())

    @property
    def displays(self) -> tuple[str, ...]:
        return _unique(p.display for p in self.playbooks)

    # One accessor per role (R56): a role never receives another role's guidance.
    def card_author_guidance(self) -> str:
        return self._guidance("card_author")

    def example_author_guidance(self) -> str:
        return self._guidance("example_author")

    def detector_author_guidance(self) -> str:
        return self._guidance("detector_author")

    def generator_guidance(self) -> str:
        return self._guidance("generator")

    def _guidance(self, role: str) -> str:
        parts = [p.fragments.get(role, "") for p in self.playbooks]
        parts = [p for p in parts if p]
        return f"{HEADING}\n\n" + "\n\n".join(parts) if parts else ""


def _unique(items: Iterable[Any]) -> tuple[Any, ...]:
    return tuple(dict.fromkeys(items))


def compose(tags: Iterable[str], root: Path | None = None) -> PlaybookSet:
    """Playbooks for ``tags`` (primary first). Tags without a playbook are skipped."""
    have = set(available(root))
    return PlaybookSet(tuple(load(t, root) for t in _unique(tags) if t in have))


def with_guidance(message: str, guidance: str) -> str:
    """Append a role's guidance to its message; unchanged when there is none (legacy cards)."""
    return f"{message}\n\n{guidance}" if guidance else message
