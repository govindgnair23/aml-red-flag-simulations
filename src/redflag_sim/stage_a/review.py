"""Write ``review.md``: what a person needs to sign off a card's detector."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from redflag_sim.stage_a.examples import POSITIVE, diff_transactions

if TYPE_CHECKING:
    from redflag_sim.stage_a.pipeline import StageAResult


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_review(result: StageAResult) -> str:
    card = result.card
    lines = [
        f"# Review: {card.id} (card v{card.version})",
        "",
        f"- Status: `{card.status}`",
        f"- Model: `{result.model}`",
        f"- Detector attempts used: {len(result.attempts)}",
        f"- Result: {'all examples pass' if result.passed else 'NEEDS ATTENTION'}",
        "",
        (
            "To approve: check the conditions, the detector and the table below, then set "
            "`status: detector_approved` and bump `detector_version` in `card.yaml`."
        ),
        "",
        "## Conditions",
        "",
    ]
    lines += [
        f"- **{c.id}**: {c.text}"
        + (f" (`{c.rule}`)" if c.rule else "")
        + (f"; depends on {', '.join(c.depends_on)}" if c.depends_on else "")
        for c in card.conditions
    ]

    if result.examples.problems:
        lines += ["", "## Example problems", ""]
        lines += [f"- {p}" for p in result.examples.problems]
        lines += [
            "",
            (
                "No detector was attempted. The card's previous examples and detector were kept; "
                f"the rejected examples are in `{result.work}`."
            ),
        ]

    final = result.final_detector
    if final is not None:
        lines += [
            "",
            "## Examples vs final detector",
            "",
            "| Example | Breaks | May also break | Expected | Actual | Hits | Pass | Description |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for o in final.outcomes:
            also = ", ".join(card.dependents(o.run.breaks)) if o.run.breaks else ""
            lines.append(
                f"| {o.run.name} | {o.run.breaks or '-'} | {also or '-'} | {o.run.expected} | {o.actual} | "
                f"{len(o.result.hits)} | {'yes' if o.passed else '**no**'} | {_cell(o.run.description)} |"
            )
        errors = [o for o in final.outcomes if not o.result.ok]
        for o in errors:
            lines += ["", f"Error on `{o.run.name}`:", "", "```", o.result.error, "```"]

    runs = result.examples.runs
    positive = runs.get(POSITIVE)
    if positive is not None and positive.ok:
        lines += [
            "",
            "## Near-miss differences from the positive",
            "",
            "Each near-miss should differ from the positive only inside the intervention window.",
            "",
            "| Near-miss | Added | Removed | Changed | First day | Last day |",
            "|---|---|---|---|---|---|",
        ]
        for name, run in sorted(runs.items()):
            if name == POSITIVE or not run.ok or run.observable_dir is None:
                continue
            d = diff_transactions(positive.observable_dir, run.observable_dir)
            lines.append(
                f"| {name} | {d.added} | {d.removed} | {d.changed} | {d.first_day or '-'} | {d.last_day or '-'} |"
            )

    if final is not None:
        lines += ["", f"## Detector (attempt {final.number})", "", "```sql", final.source.strip(), "```"]
    if result.attempts:
        lines += ["", "## Attempt history", ""]
        for attempt in result.attempts:
            if attempt.error:
                lines.append(f"- Attempt {attempt.number}: no detector: {_cell(attempt.error)}")
                continue
            failed = ", ".join(f"{o.run.name} ({o.actual})" for o in attempt.failures) or "none"
            lines.append(f"- Attempt {attempt.number}: failures: {failed}")
    return "\n".join(lines) + "\n"


def write_review(result: StageAResult, path: Path) -> None:
    path.write_text(render_review(result), encoding="utf-8")
