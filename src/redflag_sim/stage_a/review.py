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

    sweep = result.sweep
    if sweep is not None:
        counts = sweep.summary()
        lines += [
            "",
            "## Variant sweep",
            "",
            (
                "The positive replayed with the settings below; the expected verdict is computed from "
                "the card parameters, never from a detector."
            ),
            "",
            "- " + ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in counts.items()),
            "",
            "| Variant | Probes | Expected | Detector | Result |",
            "|---|---|---|---|---|",
        ]
        for o in sweep.outcomes:
            status = o.status if o.status == "pass" else f"**{o.status.replace('_', ' ')}**"
            if o.ambiguous:
                status += f" (edge question: {', '.join(o.ambiguous)})"
            lines.append(
                f"| {_cell(o.variant.name)} | {', '.join(o.variant.params) or '-'} | "
                f"{o.expected or '-'} | {o.actual or '-'} | {status} |"
            )

    if sweep is not None and (sweep.not_buildable or sweep.uncovered):
        lines += [
            "",
            "## Not buildable at this institution",
            "",
            "The institution profile forbids these settings, so they were not built or judged.",
            "",
        ]
        lines += [f"- {_cell(o.variant.name)}: {_cell(o.detail)}" for o in sweep.not_buildable]
        if sweep.uncovered:
            lines += ["", "**Untested here:** no variant of " + ", ".join(sweep.uncovered)
                      + " can be built at this institution, so the check cannot pass with this profile."]

    if final is not None and final.checks:
        lines += ["", "## Checks", ""]
        for check in final.checks:
            label = {"background": "Background silence", "over_citation": "No over-citation"}[check.name]
            lines.append(f"- {label}: {'pass' if check.passed else '**fail**'}; " + _cell("; ".join(check.findings)))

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
            failed = [f"{o.run.name} ({o.actual})" for o in attempt.failures]
            if attempt.sweep is not None:
                failed += [f"variant {o.variant.name} ({o.actual})" for o in attempt.sweep.detector_failures]
            failed += [f"{c.name.replace('_', '-')} check" for c in attempt.checks if not c.passed]
            lines.append(f"- Attempt {attempt.number}: failures: {_cell(', '.join(failed) or 'none')}")
    return "\n".join(lines) + "\n"


def write_review(result: StageAResult, path: Path) -> None:
    path.write_text(render_review(result), encoding="utf-8")
