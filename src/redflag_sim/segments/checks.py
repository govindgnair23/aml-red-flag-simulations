"""Normal is checked against approved red flags (R96).

Two checks, both deterministic and without retries (resampling until a detector is silent is
not allowed):

1. **Ordinary populations.** For each template alone, and for the given templates mixed,
   ``size`` customers per seed are generated with ``SegmentBackground`` over Stage A's
   ``BACKGROUND_PERIOD``, and **every** approved detector runs on them (Stage B's final check
   runs them all, so an unselected card that fires on ordinary customers would fail a run).
   Any hit is a ``fires_on_ordinary`` clash.
2. **Positive replay.** Each card's committed positive (``examples/positive.py`` next to its
   detector) is first built once without an override, to find its *evidence owner*: the
   customer owning the accounts its evidence rows post to (``evidence_owner``). It is then
   rebuilt in the sandbox with ``inputs/normal_override.json``: a true profile drawn from the
   template and that customer's position, so the evidence owner (not merely the first customer
   given a normal model) carries that segment's ordinary activity
   (``world.core.use_normal_override``). A replay whose override did not reach that customer is
   ``replay_failed``. The card's detector then runs on it:
   - a hit citing an ordinary row (not evidence) is ``cites_ordinary``
     (``stage_a.checks.overcitation_check``);
   - a positive that fails to build is ``replay_failed``, a detector that errors is
     ``detector_error`` and a detector silent on its own positive is ``positive_silent``:
     reported, never skipped.

Detectors and positive scripts are model-written and run only through the sandbox runner
(``detect.run_detector``, ``stage_b.episode.run_build``). Everything written stays under
``work_dir``. ``check_key`` names the combination a result belongs to.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from redflag_sim.cards.scope import code_words
from redflag_sim.detect import DetectorResult, run_detector
from redflag_sim.segments import activity
from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.segments.truth import draw_true_profile
from redflag_sim.stage_a.checks import overcitation_check
from redflag_sim.stage_a.examples import POSITIVE, ExampleRun
from redflag_sim.stage_a.tools import BACKGROUND_PERIOD
from redflag_sim.stage_b.accept import ApprovedDetector
from redflag_sim.stage_b.background import build_background
from redflag_sim.stage_b.background_segments import SegmentBackground
from redflag_sim.stage_b.episode import run_build
from redflag_sim.world import World
from redflag_sim.world.institution import Profile
from redflag_sim.world.measure import read_csv, transaction_rows

__all__ = ["DEFAULT_SEEDS", "DEFAULT_SIZE", "POPULATION", "REPLAY", "Clash", "ClashKind", "ClashPhase", "check_key", "check_segments", "evidence_owner"]

ClashKind = Literal["fires_on_ordinary", "cites_ordinary", "replay_failed", "detector_error", "positive_silent"]
#: Which check found a clash: the ordinary populations, or the replay of the card's positive.
ClashPhase = Literal["population", "replay"]
POPULATION, REPLAY = "population", "replay"

#: Seeds of the ordinary populations (and of the replay profiles) per template.
DEFAULT_SEEDS: tuple[int, ...] = (11, 12, 13)
#: Customers per generated population.
DEFAULT_SIZE = 30
#: Longest failure text kept in a clash's example.
_ERROR_CHARS = 300
_TEMP_ROOT = re.compile(r"<tmp>/redflag-[A-Za-z]+-[A-Za-z0-9_]+")


@dataclass(frozen=True)
class Clash:
    """A card and a set of segments that don't go together until the user resolves it."""

    flag_id: str
    #: The segments of the population (one alone, or every given one for the mixed population).
    segment_ids: tuple[str, ...]
    kind: ClashKind
    #: A plain sentence with the ordinary customer's activity, or the failure.
    example: str
    #: Which check found it. Left empty, it follows the kind: ``fires_on_ordinary`` and
    #: ``detector_error`` are population clashes, the rest replay clashes. ``check_segments``
    #: always sets it, since a ``detector_error`` can come from either check.
    phase: ClashPhase | str = ""

    def __post_init__(self) -> None:
        if not self.phase:
            phase = POPULATION if self.kind in ("fires_on_ordinary", "detector_error") else REPLAY
            object.__setattr__(self, "phase", phase)
        if self.phase not in (POPULATION, REPLAY):
            raise ValueError(f"unknown clash phase {self.phase!r}")


# --------------------------------------------------------------------------- key
def check_key(
    detectors: Sequence[tuple[str, int, str]],
    templates: Sequence[tuple[str, int, str]],
    institution_version: int,
    institution_sha: str,
) -> str:
    """The combination a check result belongs to: every ``(flag_id, card version, detector sha)``,
    every ``(segment_id, version, sha)``, the institution profile and the generation rules version.

    Pure and order-insensitive.
    """
    content = {
        "detectors": sorted([str(f), int(v), str(s)] for f, v, s in detectors),
        "templates": sorted([str(t), int(v), str(s)] for t, v, s in templates),
        "institution": [int(institution_version), str(institution_sha)],
        "generation_rules_version": activity.GENERATION_RULES_VERSION,
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


# --------------------------------------------------------------------------- check
class _Clashes:
    """Clashes in first-seen order, one per (flag, segments, kind), keeping the first example."""

    def __init__(self) -> None:
        self._first: dict[tuple[str, tuple[str, ...], ClashKind, str], str] = {}

    def add(self, flag_id: str, segment_ids: tuple[str, ...], kind: ClashKind, example: str,
            phase: ClashPhase = REPLAY) -> None:
        self._first.setdefault((flag_id, segment_ids, kind, phase), example)

    def result(self) -> list[Clash]:
        return [Clash(f, s, k, example, phase) for (f, s, k, phase), example in self._first.items()]


def check_segments(
    detectors: Sequence[ApprovedDetector],
    templates: Sequence[SegmentTemplate],
    institution: Profile,
    work_dir: Path,
    *,
    seeds: tuple[int, ...] = DEFAULT_SEEDS,
    size: int = DEFAULT_SIZE,
) -> list[Clash]:
    """Every approved detector against ordinary customers from ``templates`` (each alone, then
    all mixed), then each card's positive replayed with each template's ordinary activity.

    Same inputs, same clashes: no resampling, no retries. Writes only under ``work_dir``.
    """
    if not templates:
        raise ValueError("check_segments needs at least one template")
    work_dir = Path(work_dir)
    temps = sorted(templates, key=lambda t: (t.segment_id, t.version))
    dets = sorted(detectors, key=lambda d: (d.flag_id, d.version, str(d.detector)))
    populations: list[tuple[SegmentTemplate, ...]] = [(t,) for t in temps]
    if len(temps) > 1:
        populations.append(tuple(temps))
    clashes = _Clashes()

    start, end = BACKGROUND_PERIOD
    for population in populations:
        ids = tuple(t.segment_id for t in population)
        fired: dict[str, list[tuple[Path, DetectorResult]]] = {}
        for seed in seeds:
            world_dir = build_background(
                work_dir / "populations" / "+".join(ids) / f"seed_{seed}", seed=seed, size=size,
                start=start, end=end, institution=institution, provider=SegmentBackground(population),
            )
            for det in dets:
                result = run_detector(det.detector, world_dir / "observable", flag_id=det.flag_id)
                if not result.ok:
                    clashes.add(det.flag_id, ids, "detector_error",
                                f"The {det.flag_id} detector raised an error on ordinary customers in "
                                f"{_names(population)}: {_short(result.error, work_dir)}", POPULATION)
                elif result.fired:
                    fired.setdefault(det.flag_id, []).append((world_dir, result))
        for det in dets:
            runs = fired.get(det.flag_id)
            if runs:
                example = _fires_sentence(det.flag_id, population, runs, len(seeds))
                clashes.add(det.flag_id, ids, "fires_on_ordinary", example, POPULATION)

    for det in dets:
        positive = det.detector.parent / "examples" / f"{POSITIVE}.py"
        owner: int | str | None = None
        if positive.is_file():
            owner = _baseline_owner(det, positive, institution, work_dir)
        for template in temps:
            ids = (template.segment_id,)
            if not positive.is_file():
                clashes.add(det.flag_id, ids, "replay_failed",
                            f"The {det.flag_id} card has no committed positive example to replay with "
                            f"{_names((template,))} ordinary activity.")
                continue
            if isinstance(owner, str):
                clashes.add(det.flag_id, ids, "replay_failed", owner)
                continue
            for seed in seeds:
                _replay(det, template, seed, positive, institution, work_dir, clashes, owner)
    return clashes.result()


def evidence_owner(world_dir: Path) -> int | None:
    """The position (creation order, as in ``customers.csv``) of the customer owning the most
    evidence rows of an exported world, the first such customer on a tie; None without evidence."""
    evidence = {r["txn_id"] for r in read_csv(world_dir / "answer" / "evidence.csv")}
    owners = {a["account_id"]: a["customer_id"] for a in read_csv(world_dir / "observable" / "accounts.csv")}
    counts: dict[str, int] = {}
    for row in read_csv(world_dir / "observable" / "transactions.csv"):
        if row["txn_id"] in evidence and row["account_id"] in owners:
            counts[owners[row["account_id"]]] = counts.get(owners[row["account_id"]], 0) + 1
    order = [c["customer_id"] for c in read_csv(world_dir / "observable" / "customers.csv")]
    ranked = [i for i, cid in enumerate(order) if counts.get(cid)]
    if not ranked:
        return None
    return max(ranked, key=lambda i: (counts[order[i]], -i))


def _baseline_owner(det: ApprovedDetector, positive: Path, institution: Profile, work_dir: Path) -> int | str:
    """The evidence owner's position from one build without an override, or why it can't be found."""
    out = work_dir / "replays" / _safe(det.flag_id) / f"v{det.version}" / "baseline"
    run = run_build(positive, out, institution=institution)
    if not run.ok or run.world_dir is None:
        return (f"The {det.flag_id} positive example failed to build as committed, so the customer its red flag "
                f"is planted on can't be found: {_short(run.error, work_dir)}")
    owner = evidence_owner(run.world_dir) if (run.world_dir / "answer" / "evidence.csv").is_file() else None
    if owner is None:
        return (f"The {det.flag_id} positive example built, but tagged no evidence rows, so the customer its red "
                "flag is planted on is unknown.")
    return owner


def _replay(
    det: ApprovedDetector, template: SegmentTemplate, seed: int, positive: Path,
    institution: Profile, work_dir: Path, clashes: _Clashes, owner: int | None = None,
) -> None:
    ids = (template.segment_id,)
    who = _names((template,))
    profile = draw_true_profile(World(seed=seed, institution=institution), template, f"replay/{template.segment_id}")
    out = work_dir / "replays" / _safe(det.flag_id) / f"v{det.version}" / template.segment_id / f"seed_{seed}"
    override = {"profile": profile.to_dict(), "customer": owner}
    run = run_build(positive, out, institution=institution, normal_override=override)
    if not run.ok or run.world_dir is None:
        clashes.add(det.flag_id, ids, "replay_failed",
                    f"The {det.flag_id} positive example failed to build with {who} ordinary activity "
                    f"around it: {_short(run.error, work_dir)}")
        return
    if owner is not None:
        order = [c["customer_id"] for c in read_csv(run.world_dir / "observable" / "customers.csv")]
        reached = run.meta.get("override_customer")
        if owner >= len(order) or reached != order[owner]:
            clashes.add(det.flag_id, ids, "replay_failed",
                        f"The {det.flag_id} positive example built, but {who} ordinary activity never reached the "
                        "customer its red flag is planted on (that customer was given no ordinary activity), so "
                        "the replay checks nothing.")
            return
    observable = run.world_dir / "observable"
    result = run_detector(det.detector, observable, flag_id=det.flag_id)
    if not result.ok:
        clashes.add(det.flag_id, ids, "detector_error",
                    f"The {det.flag_id} detector raised an error on its positive example with {who} "
                    f"ordinary activity around it: {_short(result.error, work_dir)}")
        return
    if not result.fired:
        clashes.add(det.flag_id, ids, "positive_silent",
                    f"The {det.flag_id} detector stayed silent on its own positive example with {who} "
                    "ordinary activity around it.")
        return
    evidence_file = run.world_dir / "answer" / "evidence.csv"
    if not evidence_file.is_file():
        clashes.add(det.flag_id, ids, "replay_failed",
                    f"The {det.flag_id} positive example built with {who} ordinary activity around it, "
                    "but exported no evidence file, so its planted rows are unknown.")
        return
    with evidence_file.open(newline="", encoding="utf-8") as handle:
        evidence = tuple(row["txn_id"] for row in csv.DictReader(handle))
    example = ExampleRun(name=POSITIVE, script=positive, ok=True, expected="fire",
                         observable_dir=observable, evidence_txn_ids=evidence)
    if overcitation_check(det.card, [(POSITIVE, example, result)]).passed:
        return
    extra = sorted({t for hit in result.hits for t in hit.txn_ids} - set(evidence))
    rows = transaction_rows(run.world_dir, extra)
    clashes.add(det.flag_id, ids, "cites_ordinary",
                f"Replaying the {det.flag_id} positive example with {who} ordinary activity around it, "
                f"the detector also cited {len(rows)} ordinary transaction{'s' if len(rows) != 1 else ''} "
                f"alongside the planted ones: {_activity(rows)}.")


# --------------------------------------------------------------------------- wording
def _names(population: Sequence[SegmentTemplate]) -> str:
    names = [t.name for t in population]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] + " mixed"


def _short(error: str, work_dir: Path) -> str:
    """The failure's last line, with ``work_dir``, temp and sandbox paths replaced by placeholders, so a
    stored example is the same whichever directory the check ran in."""
    lines = [line.strip() for line in (error or "").strip().splitlines() if line.strip()]
    text = _unpathed(lines[-1] if lines else "no error text", work_dir)
    return text if len(text) <= _ERROR_CHARS else text[: _ERROR_CHARS - 1] + "…"


def _unpathed(text: str, work_dir: Path) -> str:
    tmp = Path(tempfile.gettempdir())
    places = {str(work_dir): "<work>", str(work_dir.resolve()): "<work>",
              str(tmp): "<tmp>", str(tmp.resolve()): "<tmp>"}
    for path in sorted(places, key=len, reverse=True):  # work_dir often lies inside the temp dir
        text = text.replace(path, places[path])
    # The runners' own mkdtemp roots (redflag-detect-…, redflag-settings-…) and the sandbox under them.
    return _TEMP_ROOT.sub("<tmp>/<sandbox>", text)


def _safe(flag_id: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in flag_id) or "card"


def _activity(rows: list[dict[str, str]]) -> str:
    """Rows in plain words: "3 transactions (cash deposits at a teller) totalling $4,210.00 between
    2025-02-03 and 2025-02-20"."""
    if not rows:
        return "no rows"
    codes = tuple(sorted({r["code"] for r in rows}))
    total = sum((Decimal(r["amount"]) for r in rows), Decimal(0))
    days = sorted(r["ts"][:10] for r in rows)
    when = f"on {days[0]}" if days[0] == days[-1] else f"between {days[0]} and {days[-1]}"
    n = len(rows)
    return f"{n} transaction{'s' if n != 1 else ''} ({code_words(codes)}) totalling ${total:,.2f} {when}"


def _fires_sentence(
    flag_id: str, population: Sequence[SegmentTemplate], runs: list[tuple[Path, DetectorResult]], total: int,
) -> str:
    world_dir, result = runs[0]
    hit = min(result.hits, key=lambda h: (h.window_start, h.txn_ids))
    rows = transaction_rows(world_dir, hit.txn_ids)
    customers = {c["customer_id"]: c for c in read_csv(world_dir / "observable" / "customers.csv")}
    owners = {a["account_id"]: a["customer_id"] for a in read_csv(world_dir / "observable" / "accounts.csv")}
    cited = [customers[owners[r["account_id"]]] for r in rows if owners.get(r["account_id"]) in customers]
    kinds = sorted({c["occupation_or_industry"] for c in cited})
    whose = (f"a {kinds[0]} customer's" if len(kinds) == 1 and len({c["customer_id"] for c in cited}) == 1
             else f"customers' ({', '.join(kinds)})" if kinds else "the cited")
    hits = sum(len(r.hits) for _, r in runs)
    return (f"Ordinary customers in {_names(population)} trigger the {flag_id} detector: it fired "
            f"{hits} time{'s' if hits != 1 else ''} in {len(runs)} of {total} generated "
            f"population{'s' if total != 1 else ''}. For example, {whose} {_activity(rows)}.")
