"""Checks that SQL review used to cover (R32): background silence and no over-citation.

- **Background silence.** The detector runs on several worlds of ordinary activity
  (different seeds, retail plus small-business customers). Any hit is a failure. The
  author is told how many worlds it fired on and which parameter the cited
  transactions fail (found by measuring them against the card, like the sweep's
  oracle), never the data itself.
- **Over-citation.** On the positive and on every variant that should fire, the cited
  ``txn_ids`` must be evidence-tagged postings. Citing rent or card spend in the same
  window is a failure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from redflag_sim.cards import Card
from redflag_sim.cards.render import format_value
from redflag_sim.cards.scope import code_words
from redflag_sim.detect import DetectorResult, run_detector
from redflag_sim.stage_a.examples import ExampleRun
from redflag_sim.stage_a.oracle import expected_verdict
from redflag_sim.world.measure import branch_states, measure_rows, transaction_rows


@dataclass(frozen=True)
class CheckResult:
    name: str  # "background" | "over_citation"
    passed: bool
    #: For the technical details and the evidence pack (counts, never transaction data).
    findings: tuple[str, ...] = ()
    #: What the detector author is told.
    feedback: tuple[str, ...] = ()
    details: dict[str, Any] = field(default_factory=dict)


def likely_mishandled(card: Card, observable_dir: Path, txn_ids: tuple[str, ...]) -> list[str]:
    """Parameters the cited transactions fail, measured like the sweep measures variants."""
    world_dir = observable_dir.parent
    rows = transaction_rows(world_dir, txn_ids)
    realized = measure_rows(
        ((d.name, card.measure_for(d)) for d in card.variation_dimensions if d.measure), rows, branch_states(world_dir)
    )
    return list(expected_verdict(card, realized).failing)


def _param_phrase(card: Card, ref: str) -> str:
    p = card.param(ref)
    cid = ref.partition(".")[0]
    return f"{ref} in {cid} ({card.condition(cid).text.strip()}; threshold {p.comparison} {format_value(p)})"


def background_check(card: Card, detector: Path, worlds: list[Path]) -> CheckResult:
    """The detector must stay silent on every background world."""
    fired: dict[str, int] = {}
    errors: list[str] = []
    suspects: list[str] = []
    for observable in worlds:
        result = run_detector(detector, observable, flag_id=card.id)
        label = observable.parent.name
        if not result.ok:
            errors.append(result.error)
            continue
        if result.fired:
            fired[label] = len(result.hits)
            for hit in result.hits[:5]:
                for ref in likely_mishandled(card, observable, hit.txn_ids):
                    if ref not in suspects:
                        suspects.append(ref)
    if not fired and not errors:
        return CheckResult("background", True, (f"silent on {len(worlds)} background worlds",))
    findings = [f"fired on {label}: {n} hit(s)" for label, n in fired.items()]
    findings += [f"error: {e}" for e in errors]
    feedback = []
    if fired:
        where = (
            f"It fired on ordinary bank activity, where the red flag is not present, in {len(fired)} of "
            f"{len(worlds)} background worlds."
        )
        if suspects:
            feedback.append(
                where + " The transactions it cited do not meet "
                + "; ".join(_param_phrase(card, r) for r in suspects)
                + ". It most likely mishandles that condition."
            )
        else:
            plain = [c.id for c in card.conditions if not c.params]
            hint = f" Check the conditions without thresholds ({', '.join(plain)})." if plain else ""
            feedback.append(where + " The cited transactions meet every measured threshold." + hint)
    if errors:
        feedback.append(f"It raised an error on ordinary bank activity: {errors[0]}")
    return CheckResult("background", False, tuple(findings), tuple(feedback),
                       {"fired": fired, "suspects": suspects})


def out_of_scope(card: Card, rows: list[dict[str, str]]) -> list[tuple[str, tuple[str, ...]]]:
    """Per scoped condition, the codes of these rows that its confirmed scope leaves out."""
    out = []
    for c in card.conditions:
        scope = card.scope_of(c.id) if c.scope is not None and c.scope.same_as is None else None
        if scope is None:
            continue
        left_out = sorted({r["code"] for r in rows if r["direction"] == scope.direction} - set(scope.codes))
        if left_out:
            out.append((c.id, tuple(left_out)))
    return out


def overcitation_check(card: Card, cases: list[tuple[str, ExampleRun, DetectorResult]]) -> CheckResult:
    """Cited ``txn_ids`` must be evidence postings, on every case that fired as it should.

    When the extra transactions are kinds a condition's confirmed scope leaves out (e.g.
    card purchases for "money moving on"), the author is told those kinds, never the data.
    """
    findings, feedback = [], []
    checked = 0
    for label, run, result in cases:
        if not result.ok or not result.fired:
            continue
        checked += 1
        evidence = set(run.evidence_txn_ids)
        extra = {t for hit in result.hits for t in hit.txn_ids} - evidence
        if extra:
            findings.append(f"{label}: cited {len(extra)} transaction(s) that are not part of the red flag")
            scoped = out_of_scope(card, transaction_rows(run.observable_dir.parent, extra))
            hint = "".join(
                f" They include {code_words(codes)} ({', '.join(codes)}), which the confirmed scope of {cid} "
                f"leaves out: {cid} counts only {', '.join(card.scope_of(cid).codes)}."
                for cid, codes in scoped
            ) or " (for example ordinary debits in the same window)."
            feedback.append(
                f"On {label}, the hits' txn_ids include {len(extra)} transaction(s) that do not make the "
                f"red flag true.{hint} Count and cite only the transactions that satisfy the conditions."
            )
    if not findings:
        return CheckResult("over_citation", True, (f"no over-citation on {checked} firing case(s)",))
    return CheckResult("over_citation", False, tuple(findings), tuple(feedback[:3]))
