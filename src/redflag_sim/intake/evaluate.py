"""Routing evaluation: score a ``TriageRouter`` on a hand-labelled set (R50, R21).

Each labelled statement has a ``primary`` tag, the ``required`` tags (the types whose
playbooks it needs; always including the primary) and optionally ``acceptable`` tags
(plausible, neither needed nor wrong). The metrics are:

- **primary accuracy:** the router's primary tag equals the labelled primary;
- **missed-type rate:** the share of statements where at least one required tag is
  missing from the router's tag set (counted once per statement, however many are missing);
- **Brier score:** over every (statement, tag) pair, ``(p - y)^2`` with ``p`` the router's
  probability (0 when the tag is absent) and ``y`` 1 for required tags. Acceptable tags are
  left out, since either answer is right for them;
- **reliability table:** the tags the router actually emitted, binned by probability, with
  how often they were required; empty bins are kept with no rate;
- **per-tag confusion:** true positives, false positives (emitted, neither required nor
  acceptable) and false negatives (required, not emitted).

A router error counts as a wrong primary and a miss of every required tag.

This module is internal: the report names tags and backends and is for developers only.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from redflag_sim.intake.extract import IntakeError, Statement
from redflag_sim.intake.routing import TAGS, Routing, TriageRouter

#: Default location of the labelled set (a fixture, kept in the repository).
LABELLED_SET = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "routing" / "labelled_flags.yaml"
#: Success criteria from the plan.
PRIMARY_TARGET = 0.85
MISSED_TARGET = 0.05
BINS = 10


class EvaluationError(ValueError):
    """The labelled set is malformed."""


@dataclass(frozen=True)
class LabelledFlag:
    id: str
    text: str
    citation: str
    document: str
    primary: str
    required: frozenset[str]
    acceptable: frozenset[str] = frozenset()

    @property
    def statement(self) -> Statement:
        return Statement(self.id, self.text, self.citation)


@dataclass(frozen=True)
class LabelledSet:
    flags: list[LabelledFlag]
    #: "draft" until a person has confirmed the labels; only a confirmed set is a baseline.
    status: str = "draft"


def load_labelled(path: Path | str = LABELLED_SET) -> LabelledSet:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("flags"), list):
        raise EvaluationError("the labelled set must be a mapping with a 'flags' list")
    flags, seen = [], set()
    for raw in data["flags"]:
        flags.append(_flag(raw, seen))
    return LabelledSet(flags, str(data.get("status", "draft")))


def _flag(raw: Any, seen: set[str]) -> LabelledFlag:
    if not isinstance(raw, dict):
        raise EvaluationError("each flag must be a mapping")
    fid = str(raw.get("id", "")).strip()
    if not fid or fid in seen:
        raise EvaluationError(f"flag id {fid!r} is missing or repeated")
    seen.add(fid)
    primary = str(raw.get("primary", "")).strip().upper()
    required = frozenset(str(t).strip().upper() for t in raw.get("required") or [])
    acceptable = frozenset(str(t).strip().upper() for t in raw.get("acceptable") or [])
    for code in {primary} | required | acceptable:
        if code not in TAGS:
            raise EvaluationError(f"{fid}: unknown tag {code!r}")
    if primary not in required:
        raise EvaluationError(f"{fid}: required must include the primary tag {primary}")
    if required & acceptable:
        raise EvaluationError(f"{fid}: a tag cannot be both required and acceptable")
    text = str(raw.get("text", "")).strip()
    if not text:
        raise EvaluationError(f"{fid}: text is missing")
    return LabelledFlag(fid, text, str(raw.get("citation", "")).strip(), str(raw.get("document", "")).strip(),
                        primary, required, acceptable)


# ---------------------------------------------------------------------------- metrics
@dataclass(frozen=True)
class Bin:
    low: float
    high: float
    count: int
    mean_p: float | None
    observed: float | None


@dataclass(frozen=True)
class TagCounts:
    tp: int = 0
    fp: int = 0
    fn: int = 0


@dataclass
class Result:
    backend: str
    n: int
    primary_accuracy: float
    missed_rate: float
    brier: float
    reliability: list[Bin]
    confusion: dict[str, TagCounts]
    errors: dict[str, str] = field(default_factory=dict)
    #: Statement id -> (labelled primary, routed primary or None, missing required tags).
    misses: dict[str, tuple[str, str | None, list[str]]] = field(default_factory=dict)

    @property
    def meets_targets(self) -> bool:
        return self.primary_accuracy >= PRIMARY_TARGET and self.missed_rate < MISSED_TARGET


def score(flags: list[LabelledFlag], routings: dict[str, Routing | None], backend: str = "",
          errors: dict[str, str] | None = None) -> Result:
    """Score routings (statement id -> Routing, or None for an error) against the labels."""
    if not flags:
        raise EvaluationError("the labelled set is empty")
    correct = missed = 0
    squared: list[float] = []
    emitted: list[tuple[float, int]] = []
    counts = {code: [0, 0, 0] for code in TAGS}
    misses: dict[str, tuple[str, str | None, list[str]]] = {}
    for flag in flags:
        routing = routings.get(flag.id)
        probs = {t.code: t.probability for t in routing.tags} if routing is not None else {}
        routed_primary = routing.primary.code if routing is not None else None
        correct += routed_primary == flag.primary
        missing = sorted(flag.required - probs.keys())
        missed += bool(missing)
        if missing or routed_primary != flag.primary:
            misses[flag.id] = (flag.primary, routed_primary, missing)
        for code in TAGS:
            if code in flag.acceptable:
                continue
            y = 1 if code in flag.required else 0
            squared.append((probs.get(code, 0.0) - y) ** 2)
        for code, p in probs.items():
            if code in flag.acceptable:
                continue
            emitted.append((p, int(code in flag.required)))
            counts[code][0 if code in flag.required else 1] += 1
        for code in missing:
            counts[code][2] += 1
    n = len(flags)
    return Result(
        backend=backend, n=n, primary_accuracy=correct / n, missed_rate=missed / n,
        brier=sum(squared) / len(squared), reliability=reliability(emitted),
        confusion={code: TagCounts(*c) for code, c in counts.items() if any(c)},
        errors=dict(errors or {}), misses=misses,
    )


def reliability(pairs: Iterable[tuple[float, int]], bins: int = BINS) -> list[Bin]:
    """Bin (probability, outcome) pairs into equal-width bins; p = 1.0 falls in the last bin."""
    grouped: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for p, y in pairs:
        grouped[min(int(p * bins), bins - 1)].append((p, y))
    out = []
    for i, group in enumerate(grouped):
        if group:
            out.append(Bin(i / bins, (i + 1) / bins, len(group), sum(p for p, _ in group) / len(group),
                           sum(y for _, y in group) / len(group)))
        else:
            out.append(Bin(i / bins, (i + 1) / bins, 0, None, None))
    return out


# ---------------------------------------------------------------------------- running
def run(flags: list[LabelledFlag], router: TriageRouter, workspace: Path,
        progress: Callable[[str], None] | None = None) -> Result:
    """Route every labelled statement (live when the router is) and score the answers."""
    routings: dict[str, Routing | None] = {}
    errors: dict[str, str] = {}
    for i, flag in enumerate(flags, start=1):
        if progress is not None:
            progress(f"{router.label}: {i}/{len(flags)} {flag.id}")
        try:
            routings[flag.id] = router.route(flag.statement, flag.document, workspace / flag.id)
        except (IntakeError, RuntimeError, OSError, ValueError) as exc:
            routings[flag.id] = None
            errors[flag.id] = f"{type(exc).__name__}: {str(exc)[:200]}"
    return score(flags, routings, router.label, errors)


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def report(results: list[Result], labelled: LabelledSet, date: str) -> str:
    """A Markdown report, side by side when there are several backends."""
    lines = [f"# Routing evaluation, {date}", "",
             f"Labelled set: {len(labelled.flags)} statements, labels {labelled.status}.", ""]
    if labelled.status != "confirmed":
        lines += ["**The labels are not confirmed yet: these numbers are not a baseline.**", ""]
    lines += ["| Backend | Primary accuracy | Missed-type rate | Brier | Errors | Meets targets |",
              "|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r.backend} | {_pct(r.primary_accuracy)} | {_pct(r.missed_rate)} | {r.brier:.4f} "
                     f"| {len(r.errors)} | {'yes' if r.meets_targets else 'no'} |")
    lines += ["", f"Targets: primary accuracy ≥ {_pct(PRIMARY_TARGET)}, missed-type rate < {_pct(MISSED_TARGET)}."]
    for r in results:
        lines += ["", f"## {r.backend}", "", "### Reliability (emitted tags)", "",
                  "| Bin | Count | Mean p | Observed |", "|---|---|---|---|"]
        for b in r.reliability:
            mean = f"{b.mean_p:.2f}" if b.mean_p is not None else "-"
            obs = f"{b.observed:.2f}" if b.observed is not None else "-"
            lines.append(f"| {b.low:.1f}–{b.high:.1f} | {b.count} | {mean} | {obs} |")
        lines += ["", "### Per tag", "", "| Tag | TP | FP | FN |", "|---|---|---|---|"]
        for code, c in r.confusion.items():
            lines.append(f"| {code} | {c.tp} | {c.fp} | {c.fn} |")
        if r.misses:
            lines += ["", "### Misses", "", "| Statement | Labelled primary | Routed primary | Missing required |",
                      "|---|---|---|---|"]
            for fid, (want, got, missing) in r.misses.items():
                lines.append(f"| {fid} | {want} | {got or 'error'} | {', '.join(missing) or '-'} |")
        if r.errors:
            lines += ["", "### Errors", ""] + [f"- {fid}: {msg}" for fid, msg in r.errors.items()]
    return "\n".join(lines) + "\n"
