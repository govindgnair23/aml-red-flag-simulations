"""``report.md``: what a run produced, what it relaxed and what went wrong, in plain words."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING

from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.stage_b.combine import BACKGROUND, CheckResult, Combined, read_tables
from redflag_sim.stage_b.spec import Allocation, Relaxation, RunSpec
from redflag_sim.world.institution import Profile

if TYPE_CHECKING:
    from redflag_sim.stage_b.pipeline import SlotRecord

STATUS_WORDS = {
    "complete": "Complete: every planned episode was accepted.",
    "short": "Short: some planned episodes could not be made (see below). The bundle holds the rest.",
    "failed": "Failed: no bundle was written (see the problems below).",
}
RELAXATION_WORDS = {
    "not_available": "Not available at this institution",
    "left_out": "Left out",
    "under_placed": "Placed fewer times than asked",
    "multi_flag": "Fewer multi-flag episodes than asked",
    "infeasible_stratum": "Settings range widened",
    "infeasible_settings": "Card's own default settings used",
    "implied_co_occurrence": "Another red flag is implied (masked)",
    "not_offered": "Setting values not offered here",
}


def _section(title: str, lines: Sequence[str], empty: str = "None.") -> list[str]:
    return [f"## {title}", "", *(lines or [empty]), ""]


def render(
    spec: RunSpec,
    allocation: Allocation,
    records: Sequence[SlotRecord],
    *,
    relaxations: Sequence[Relaxation],
    checks: Sequence[CheckResult],
    problems: Sequence[str],
    status: str,
    review: Sequence[str],
    profile: Profile,
    combined: Combined | None,
    background_size: int,
    segments: Sequence[SegmentTemplate] = (),
) -> str:
    planned = len(allocation.slots)
    accepted = [r for r in records if r.accepted]
    short = planned - len(accepted)
    out = [f"# Run {spec.run_id}", "", STATUS_WORDS[status], "",
           f"- Episodes: {len(accepted)} of {planned} planned"
           + (f" (short by {short})" if short else ""),
           f"- Red flags targeted: {', '.join(spec.flag_ids)}",
           f"- Period: {spec.period_start} to {spec.period_end}; seed {spec.seed}", ""]
    if problems:
        out += _section("Problems", [f"- {p}" for p in problems])

    labels = Counter(lab["flag_id"] for r in accepted for lab in r.labels)
    single = Counter(lab["flag_id"] for r in accepted if len(r.labels) == 1 for lab in r.labels)
    coverage = ["| Red flag | Episodes labelled | Single-flag episodes |", "|---|---|---|"]
    coverage += [f"| {f} | {labels[f]} | {single[f]} |" for f in spec.flag_ids]
    out += _section("Coverage", coverage)

    shapes = Counter((r.slot.arrangement, r.slot.timing) for r in accepted)
    out += _section("Arrangements", [f"- {a}, {t}: {n}" for (a, t), n in sorted(shapes.items())])

    out += _section("Relaxations", [
        f"- {RELAXATION_WORDS.get(r.kind, r.kind)}: {r.detail}" for r in relaxations])

    masked = [f"- {r.episode_id}: {m['flag_id']} ({m['reason']})" for r in accepted for m in r.masked]
    out += _section("Masked flags (not labels; excluded from investigator scoring)", masked)

    unmade = [r for r in records if not r.accepted]
    out += _section("Quarantined and failed episodes", [
        f"- {r.slot.slot_id} ({', '.join(r.slot.flag_ids)}): {r.status} after {r.attempts} attempt(s)"
        + (f". {r.reasons[0]}" if r.reasons else "")
        for r in unmade])
    out += _section("Cards needing review", [
        f"- {f}: quarantined or its check failed in two or more episodes" for f in review])

    check_lines = [f"- {c.where}: {'ok' if c.ok else f'{len(c.problems)} problem(s)'}" for c in checks]
    out += _section("Final check", check_lines, "Not run.")

    if combined is not None:
        tables = read_tables(combined.observable_dir)
        bg = set(combined.customers_of(BACKGROUND))
        bg_accounts = {a["account_id"] for a in tables["accounts"] if a["customer_id"] in bg}
        bg_txns = sum(1 for t in tables["transactions"] if t["account_id"] in bg_accounts)
        out += _section("Background", [
            (f"- {len(bg)} background customers (asked for {background_size}), {len(bg_accounts)} accounts, "
             f"{bg_txns} transactions"),
            f"- Combined data: {len(tables['customers'])} customers, {len(tables['transactions'])} transactions"])
    if segments:
        per_segment = Counter(r.slot.segment_id for r in accepted)
        out += _section("Segments", [
            f"- {t.name} ({t.segment_id}), version {t.version} (sha256 {t.sha256()[:12]}): "
            f"{per_segment[t.segment_id]} episode(s)" for t in sorted(segments, key=lambda t: t.segment_id)])
    out += _section("Institution profile", [
        f"- Version {profile.version} (sha256 {profile.sha256()[:12]}); every build in this run used it, and the generator checked its episodes against it.",
        "- Profile set: not used (ordinary and episode customers come from the segments above)." if segments else
        "- Profile set: not used (background customers come from the default provider)."])
    return "\n".join(out)
