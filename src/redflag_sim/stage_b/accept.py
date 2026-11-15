"""Acceptance: run every approved detector on a built episode and apply the six-part rule.

For each targeted flag, all of these must hold:

1. **Tags are complete:** the slot's flags are all tagged, and no other flag is.
2. **The settings match** what the slot asked for (measured on the tagged rows).
3. **The settings are clean:** re-measuring same-kind rows in the window gives the same values.
4. **The oracle agrees twice:** the card says fire on the tagged rows *and* on the rows the
   intended detector cited.
5. **The detector covers the evidence:** its hits cite every tagged transaction, with at
   most ``OVERCITATION_SHARE`` extra untagged ones.
6. **No other detector fires**, including on history and background.

Rules 1–3 (plus history, arrangement and timing) come from the episode report
(``episode.check_episode``); this module adds 4–6, which need detector results.

Outcomes: ``accepted``; ``repairable`` (fixable, attempts left); ``masked`` (accepted, but
another detector's hit could not be repaired away by the last attempt; that flag is an
*unverified co-occurrence*, not a label); ``quarantined`` (the oracle said fire and the
intended detector stayed silent a second time); ``failed`` (attempts exhausted).

Two things come back: ``feedback`` for the generator, built only from a fixed
vocabulary plus card text (never detector text, file names or hashes), and ``record``
for the report and audit.
"""

from __future__ import annotations

import math
import shutil
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from redflag_sim.cards import Card
from redflag_sim.detect import DetectorResult, run_detector
from redflag_sim.stage_a.oracle import expected_verdict
from redflag_sim.stage_b.episode import (
    EpisodeReport,
    FlagReport,
    measured,
    slot_mismatches,
)
from redflag_sim.world.export import COLUMNS
from redflag_sim.world.measure import branch_states, measure_rows, transaction_rows

#: Untagged transactions a detector may cite beyond the tagged evidence, as a share of it.
#: Stage A allows none on its examples; episodes have realistic activity around the red flag,
#: so a little is tolerated (tune on the first live run).
OVERCITATION_SHARE = 0.5
#: Quarantine a card's slot on this many oracle-fire / detector-silent disagreements.
QUARANTINE_AFTER = 2
#: Flag a card "needs review" when this many slots quarantine on it.
REVIEW_AFTER_SLOTS = 2

ACCEPTED, REPAIRABLE, MASKED, QUARANTINED, FAILED = "accepted", "repairable", "masked", "quarantined", "failed"


@dataclass(frozen=True)
class ApprovedDetector:
    """An approved card and its frozen detector (from ``app.service.list_approved_cards``)."""

    card: Card
    detector: Path
    sha256: str

    @property
    def flag_id(self) -> str:
        return self.card.id

    @property
    def version(self) -> int:
        return self.card.version

    @classmethod
    def from_files(cls, card: Card, detector: Path) -> ApprovedDetector:
        from redflag_sim.app.evidence_pack import sha256_file

        return cls(card, detector, sha256_file(detector))

    @classmethod
    def from_approved(cls, approved: Any) -> ApprovedDetector:
        """From an ``app.service.ApprovedCard`` (card dir, detector path and approved hash)."""
        from redflag_sim.cards import load_card

        return cls(load_card(approved.card_dir), approved.detector, approved.detector_sha256)


@dataclass(frozen=True)
class Label:
    """One answer-key row: a flag verified present in the episode."""

    flag_id: str
    card_version: int
    detector_sha256: str
    evidence_txn_ids: tuple[str, ...]
    account_ids: tuple[str, ...]
    customer_ids: tuple[str, ...]
    window_start: str | None
    window_end: str | None
    variation_settings: dict[str, Any]
    evidence_jaccard: float


@dataclass(frozen=True)
class Masked:
    """An unverified co-occurrence: another flag's detector fired and could not be repaired away."""

    flag_id: str
    reason: str


@dataclass(frozen=True)
class AcceptResult:
    status: str
    feedback: tuple[str, ...] = ()
    labels: tuple[Label, ...] = ()
    masked: tuple[Masked, ...] = ()
    #: Flags whose oracle said fire while the intended detector stayed silent, this attempt.
    disagreements: tuple[str, ...] = ()
    quarantined_flags: tuple[str, ...] = ()
    #: Approved detectors that could not run on this episode: a card problem, counted towards "needs review".
    detector_errors: tuple[str, ...] = ()
    #: Internal: per detector and per flag, for the report and audit. Never shown to the generator.
    record: dict[str, Any] = field(default_factory=dict)

    @property
    def accepted(self) -> bool:
        return self.status in (ACCEPTED, MASKED)


# ------------------------------------------------------------------ evidence helpers
def covers_evidence(tagged: set[str], cited: set[str]) -> bool:
    """Rule 5: the hits cite every tagged transaction."""
    return bool(tagged) and tagged <= cited


def overcitation_limit(n_tagged: int) -> int:
    return math.floor(n_tagged * OVERCITATION_SHARE)


def jaccard(a: set[str], b: set[str]) -> float:
    return round(len(a & b) / len(a | b), 4) if a | b else 0.0


def cited_realized(card: Card, world_dir: Path, cited: Iterable[str]) -> dict[str, Any]:
    """The card's dimensions measured on the rows a detector cited (with the conditions' scopes)."""
    return measure_rows(measured(card), transaction_rows(world_dir, cited), branch_states(world_dir))


def cited_verdict(card: Card, world_dir: Path, cited: Iterable[str]) -> str | None:
    """Rule 4, second half: the card's verdict on the rows the detector cited."""
    return expected_verdict(card, cited_realized(card, world_dir, cited)).expected


def _observable_copy(world_dir: Path, work_dir: Path) -> Path:
    """A fresh ``observable/``-only copy, so no detector run can see the answer files."""
    if work_dir.exists():
        shutil.rmtree(work_dir)
    target = work_dir / "observable"
    target.mkdir(parents=True)
    for table in COLUMNS:
        shutil.copyfile(world_dir / "observable" / f"{table}.csv", target / f"{table}.csv")
    return target


# ---------------------------------------------------------------- feedback vocabulary
def _conditions(card: Card, ids: Iterable[str]) -> str:
    return "; ".join(f"{cid} ({card.condition(cid).text.strip()})" for cid in dict.fromkeys(ids))


def _partial(flag_id: str) -> str:
    return (f"Flag {flag_id}: some of the tagged activity isn't part of the pattern as the card defines it. "
            "Tag only the transactions that make the red flag true, and make each of them meet the card's "
            "conditions.")


def _overcited(flag_id: str) -> str:
    return (f"Flag {flag_id}: untagged activity around the red flag reads as part of the pattern. Keep ordinary "
            "activity of the same kind away from the red flag's accounts and dates, or make it clearly "
            "different.")


def _cited_fails(card: Card, refs: Iterable[str]) -> str:
    conds = _conditions(card, (r.partition(".")[0] for r in refs)) or "the card's conditions"
    return (f"Flag {card.id}: the activity read as this red flag, including untagged transactions near it, "
            f"does not meet {conds}. Keep ordinary activity near the red flag clearly ordinary.")


def _silent(card: Card) -> str:
    plain = [c for c in card.conditions if not c.params]
    numbered = [c for c in card.conditions if c.params]
    lines = [(f"Flag {card.id}: the episode was not recognized as this red flag, although its measured numbers "
              "match the card. Recheck the card's conditions, above all what no number captures:")]
    lines += [f"  - {c.id}: {c.text.strip()}" for c in plain]
    lines += [f"  - {c.id} (beyond its numbers): {c.text.strip()}" for c in numbered]
    return "\n".join(lines)


def _off_target(flag_id: str) -> str:
    return (f"Flag {flag_id}: activity outside the tagged red flag (for example in the prior history, or on "
            "another customer) also looks like this red flag. Keep everything except the tagged activity "
            "clearly ordinary.")


def _drifted(flag_id: str) -> str:
    return (f"Flag {flag_id}: untagged activity near the red flag changes its numbers (how many, how much or "
            "over how long). Keep ordinary activity of the same kind off the customer's accounts in the "
            "window, or make it clearly different.")


def _unintended(card: Card) -> str:
    return (f"The episode also looks like another red flag, {card.id}: {card.source.text.strip()} Change the "
            f"ordinary activity so it no longer meets {_conditions(card, (c.id for c in card.conditions))}.")


# --------------------------------------------------------------------------- accept
def implied(hit_txn_ids: Iterable[str], evidence: set[str]) -> bool:
    """A hit that cites only tagged evidence: the slot's own red flag activity also meets this card.

    The generator can't change that without breaking the slot, so it is never repair feedback.
    """
    ids = set(hit_txn_ids)
    return bool(ids) and ids <= evidence


def _flag_check(
    fr: FlagReport, det: ApprovedDetector, result: DetectorResult, world_dir: Path, evidence: set[str]
) -> tuple[str, list[str], dict[str, Any]]:
    """One targeted flag: ``ok`` | ``fix`` | ``disagree`` | ``off_target``, its feedback and its record."""
    tagged = set(fr.tagged_txn_ids)
    relevant = [h for h in result.hits if tagged & set(h.txn_ids)]
    # A hit on another slot flag's evidence (e.g. funnel deposits that also look structured) is
    # implied by the slot, not activity outside the red flag.
    off_target = [h for h in result.hits if not tagged & set(h.txn_ids) and not implied(h.txn_ids, evidence)]
    cited = {t for h in relevant for t in h.txn_ids}
    record: dict[str, Any] = {
        "tagged": len(tagged), "relevant_hits": len(relevant), "off_target_hits": len(off_target),
        "cited": len(cited), "oracle_tagged": fr.verdict,
    }
    generator_side = bool(fr.problems) or fr.verdict != "fire"
    if generator_side:
        # The episode report already says what to fix, in card language.
        status = "off_target" if off_target else "fix"
        return status, [_off_target(fr.flag_id)] if off_target else [], record
    if off_target:
        return "off_target", [_off_target(fr.flag_id)], record
    if not relevant:
        return "disagree", [_silent(det.card)], record
    feedback = []
    if not covers_evidence(tagged, cited):
        feedback.append(_partial(fr.flag_id))
    extra = cited - tagged
    record["extra_cited"] = len(extra)
    if len(extra) > overcitation_limit(len(tagged)):
        feedback.append(_overcited(fr.flag_id))
    verdict = cited_verdict(det.card, world_dir, cited)
    record["oracle_cited"] = verdict
    realized = cited_realized(det.card, world_dir, cited)
    if verdict != "fire":
        failing = expected_verdict(det.card, realized).failing if verdict == "silent" else ()
        feedback.append(_cited_fails(det.card, failing))
    elif extra and slot_mismatches(det.card, fr.requested, realized):
        # The pattern the detector (and a TMS) sees is not the one the answer key would record.
        record["cited_mismatches"] = slot_mismatches(det.card, fr.requested, realized)
        feedback.append(_drifted(fr.flag_id))
    record["jaccard"] = jaccard(tagged, cited)
    return ("fix" if feedback else "ok"), feedback, record


def accept_episode(
    report: EpisodeReport,
    approved: Sequence[ApprovedDetector],
    *,
    attempt: int,
    max_attempts: int = 3,
    prior_disagreements: Mapping[str, int] | None = None,
    work_dir: Path,
) -> AcceptResult:
    """Classify one attempt's episode. Runs every approved detector once (none if the build failed)."""
    last = attempt >= max_attempts
    retry = FAILED if last else REPAIRABLE
    if not report.built or report.world_dir is None:
        return AcceptResult(retry, tuple(report.problems), record={"attempt": attempt, "built": False})
    prior = prior_disagreements or {}
    by_id = {d.flag_id: d for d in approved}
    missing = [f for f in report.slot.flag_ids if f not in by_id]
    if missing:
        raise ValueError(f"slot flags without an approved detector: {missing}")

    observable = _observable_copy(report.world_dir, work_dir)
    results: dict[str, DetectorResult] = {}
    for det in approved:
        results[det.flag_id] = run_detector(det.detector, observable, flag_id=det.flag_id)
    record: dict[str, Any] = {
        "attempt": attempt,
        "built": True,
        "detectors": {
            f: {"ok": r.ok, "fired": r.fired, "hits": len(r.hits), "error": r.error} for f, r in results.items()
        },
        "flags": {},
    }
    errors = [f for f, r in results.items() if not r.ok]
    if errors:
        # A detector that can't run on a valid episode is a card problem, not the generator's:
        # recorded so it counts towards "needs review" (``detector_errors``).
        record["reason"] = f"a check could not run on this episode ({len(errors)})"
        record["detector_errors"] = sorted(errors)
        return AcceptResult(FAILED, detector_errors=tuple(sorted(errors)), record=record)

    feedback = list(report.issues)
    evidence = {t for fr in report.flags for t in fr.tagged_txn_ids}
    statuses: dict[str, str] = {}
    labels = []
    disagreements = []
    for fr in report.flags:
        det = by_id[fr.flag_id]
        status, extra, flag_record = _flag_check(fr, det, results[fr.flag_id], report.world_dir, evidence)
        statuses[fr.flag_id] = status
        record["flags"][fr.flag_id] = {**flag_record, "status": status}
        feedback.extend(extra)
        if status == "disagree":
            disagreements.append(fr.flag_id)
        if status == "ok":
            labels.append(Label(
                flag_id=fr.flag_id,
                card_version=det.version,
                detector_sha256=det.sha256,
                evidence_txn_ids=fr.tagged_txn_ids,
                account_ids=fr.account_ids,
                customer_ids=fr.customer_ids,
                window_start=fr.first_day.isoformat() if fr.first_day else None,
                window_end=fr.last_day.isoformat() if fr.last_day else None,
                variation_settings=dict(fr.realized),
                evidence_jaccard=flag_record["jaccard"],
            ))
    fired = [f for f, r in results.items() if f not in report.slot.flag_ids and r.fired]
    implied_by_slot = [f for f in fired if all(implied(h.txn_ids, evidence) for h in results[f].hits)]
    unintended = [f for f in fired if f not in implied_by_slot]
    record["unintended"] = unintended
    record["implied"] = implied_by_slot
    implied_masks = tuple(Masked(f, "the slot's own red flag activity also meets this card") for f in implied_by_slot)
    quarantined = tuple(f for f in disagreements if prior.get(f, 0) + 1 >= QUARANTINE_AFTER)
    if quarantined:
        record["quarantined"] = list(quarantined)
        return AcceptResult(QUARANTINED, tuple(feedback), disagreements=tuple(disagreements),
                            quarantined_flags=quarantined, record=record)
    targets_ok = not report.issues and all(s == "ok" for s in statuses.values())
    if targets_ok and not unintended:
        if implied_masks:
            return AcceptResult(MASKED, labels=tuple(labels), masked=implied_masks, record=record)
        return AcceptResult(ACCEPTED, labels=tuple(labels), record=record)
    if targets_ok and last:
        masked = implied_masks + tuple(
            Masked(f, "another approved red flag also fired and could not be repaired away") for f in unintended)
        return AcceptResult(MASKED, labels=tuple(labels), masked=masked, record=record)
    feedback += [_unintended(by_id[f].card) for f in unintended]
    return AcceptResult(retry, tuple(feedback), disagreements=tuple(disagreements), record=record)


def cards_needing_review(quarantines: Iterable[tuple[int, str]]) -> list[str]:
    """Cards quarantined (or whose detector errored) in at least ``REVIEW_AFTER_SLOTS`` distinct slots.

    Given (slot index, flag id) pairs; the pipeline adds a pair for each ``AcceptResult.detector_errors``.
    """
    slots = Counter(flag for _, flag in set(quarantines))
    return sorted(f for f, n in slots.items() if n >= REVIEW_AFTER_SLOTS)
