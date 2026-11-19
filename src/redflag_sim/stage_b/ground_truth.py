"""The run's ground truth for self-evaluation: ``answer/ground_truth.csv`` and ``answer/HOW_TO_EVALUATE.md``.

There is no scorer to run against yet, so the bundle carries what a person needs to score
their own monitoring system or AI investigator: one row per (episode, red flag), with plain
names, the customers, accounts and evidence transactions, the dates an alert may fall in,
and whether the row is scored at all, plus written matching rules and a worked example.
"""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from redflag_sim.stage_b.accept import ApprovedDetector

if TYPE_CHECKING:
    from redflag_sim.stage_b.combine import Combined
    from redflag_sim.stage_b.pipeline import SlotRecord

#: An alert still counts for a red flag up to this many days after its last evidence day.
ALERT_GRACE_DAYS = 30
LABEL, MASKED = "label", "masked (don't score)"
COLUMNS = ("episode_id", "red_flag", "flag_id", "candidate_id", "status", "only_flag_in_episode",
           "customer_ids", "account_ids", "evidence_txn_ids", "n_evidence_txns", "window_start", "window_end",
           "alerts_count_until", "citation", "statement")


def plain_name(flag_id: str) -> str:
    """``rf_cash_structuring`` -> ``Cash structuring``."""
    words = flag_id.removeprefix("rf_").replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def _statement(det: ApprovedDetector | None) -> tuple[str, str]:
    if det is None:
        return "", ""
    text = " ".join(det.card.source.text.split()).removeprefix("Paraphrase:").strip()
    return det.card.source.citation, text[:1].upper() + text[1:]


@dataclass(frozen=True)
class Row:
    episode_id: str
    flag_id: str
    status: str
    only_flag: bool
    customer_ids: tuple[str, ...]
    account_ids: tuple[str, ...]
    evidence_txn_ids: tuple[str, ...]
    window_start: str
    window_end: str

    @property
    def alerts_count_until(self) -> str:
        if not self.window_end:
            return ""
        return (date.fromisoformat(self.window_end) + timedelta(days=ALERT_GRACE_DAYS)).isoformat()


def ground_truth_rows(records: Sequence[SlotRecord], combined: Combined) -> list[Row]:
    rows = []
    for r in records:
        only = len(r.labels) == 1
        for lab in r.labels:
            rows.append(Row(r.episode_id, lab["flag_id"], LABEL, only, tuple(lab["customer_ids"]),
                            tuple(lab["account_ids"]), tuple(lab["evidence_txn_ids"]),
                            lab["window_start"] or "", lab["window_end"] or ""))
        for m in r.masked:
            rows.append(Row(r.episode_id, m["flag_id"], MASKED, False, tuple(combined.customers_of(r.episode_id)),
                            (), (), "", ""))
    return sorted(rows, key=lambda row: (row.episode_id, row.status != LABEL, row.flag_id))


def write_ground_truth(
    answer_dir: Path,
    records: Sequence[SlotRecord],
    combined: Combined,
    approved: Sequence[ApprovedDetector],
    candidate_ids: Mapping[str, str],
) -> list[Row]:
    by_id = {d.flag_id: d for d in approved}
    rows = ground_truth_rows(records, combined)
    with (answer_dir / "ground_truth.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(COLUMNS)
        for row in rows:
            citation, statement = _statement(by_id.get(row.flag_id))
            writer.writerow([
                row.episode_id, plain_name(row.flag_id), row.flag_id, candidate_ids.get(row.flag_id, ""), row.status,
                "yes" if row.only_flag else "no", ";".join(row.customer_ids), ";".join(row.account_ids),
                ";".join(row.evidence_txn_ids), len(row.evidence_txn_ids), row.window_start, row.window_end,
                row.alerts_count_until, citation, statement,
            ])
    (answer_dir / "HOW_TO_EVALUATE.md").write_text(guide(rows, approved, candidate_ids), encoding="utf-8")
    return rows


def guide(rows: Sequence[Row], approved: Sequence[ApprovedDetector], candidate_ids: Mapping[str, str]) -> str:
    labels = [r for r in rows if r.status == LABEL]
    per_flag = Counter(r.flag_id for r in labels)
    single = Counter(r.flag_id for r in labels if r.only_flag)
    episodes = sorted({r.episode_id for r in rows})
    lines = [
        "# How to evaluate with this ground truth",
        "",
        ("This folder is the answer key. **Never load it into the system you are testing.** Give your "
        "monitoring system only `observable/`, and your AI investigator only the folders in `investigator/`."),
        "",
        "`ground_truth.csv` has one row per episode and red flag:",
        "",
        ("- `status`: `label` rows are the red flags verified present. `masked (don't score)` rows are red flags "
        "that also appeared in that episode but could not be verified; leave them out of every count, "
        "whether or not your system found them."),
        "- `only_flag_in_episode`: `yes` when the row is the episode's only labelled red flag.",
        ("- `customer_ids`, `account_ids`, `evidence_txn_ids`: who and what shows the red flag (lists separated "
        "by `;`)."),
        ("- `window_start`, `window_end`: the first and last day of the evidence. `alerts_count_until` is "
        f"`window_end` plus {ALERT_GRACE_DAYS} days."),
        "- `candidate_id`: the ID the investigator folders use for this red flag (`C01`, ...).",
        "",
        f"This run has {len(episodes)} episode(s) and {len(labels)} labelled red flag(s):",
        "",
        "| Red flag | Candidate | Episodes labelled | Of them, the only red flag |",
        "|---|---|---|---|",
        *[f"| {plain_name(f)} (`{f}`) | {candidate_ids.get(f, '')} | {per_flag[f]} | {single[f]} |"
          for f in sorted(per_flag)],
        "",
        "## Monitoring system (recall per red flag)",
        "",
        ("1. Run your monitoring system on `observable/` and export its alerts with the customer or account "
        "they are on and the alert date."),
        ("2. An alert **catches** a `label` row when it is on one of the row's customers or accounts and its "
        "date is between `window_start` and `alerts_count_until`, inclusive. One alert may catch several rows."),
        "3. **Recall** for a red flag = rows of that red flag caught / rows of that red flag.",
        ("   - **Headline:** count only rows with `only_flag_in_episode = yes`. An alert there can only be "
        "about that red flag."),
        ("   - **Upper bound:** count every `label` row. An alert on a customer with two red flags credits both, "
        "so this can overstate what your rules found."),
        ("4. Alerts on customers that are in no row are on background customers (ordinary activity). They are "
        "not misses and not catches; list them separately. They don't measure false positives: the background "
        "is too small for that."),
        "",
        "## AI investigator (per episode)",
        "",
        ("1. Give the investigator one folder from `investigator/` at a time. It holds the episode's customers, "
        "a few background customers and `candidates.md`. Ask it which candidates are present and which "
        "transactions show each."),
        ("2. For the episode, compare the candidate IDs it names with the episode's `label` rows (use "
        "`candidate_id`). Ignore candidates that match a `masked` row."),
        "   - **Precision** = correct candidates named / candidates named.",
        "   - **Recall** = correct candidates named / `label` rows for the episode.",
        "   - **F1** = 2 × precision × recall / (precision + recall). Average each over the episodes.",
        ("3. Optionally, for each correct candidate, compare the transactions it cites with `evidence_txn_ids`: "
        "**overlap** = transactions in both / transactions in either."),
        "",
        "## Worked example",
        "",
        ("Say a run has a structuring row on customer `C1` (evidence 3–9 March, so alerts count until 8 April) "
        "and a funnel account row on customer `C2` (evidence 24 February–3 April, so alerts count until 3 May), "
        "each the only red flag in its episode."),
        "",
        ("- Your monitoring system alerts on `C1` on 10 March, on `C2` on 20 May and on a background customer "
        "`B7` on 1 June."),
        ("- Structuring is caught (10 March is inside 3 March–8 April): recall 1/1. The funnel account is missed "
        "(20 May is after 3 May): recall 0/1. The alert on `B7` is a background alert."),
        ("- An investigator shown the `C1` episode names `C01` and `C02` where only `C01` is labelled: "
        "precision 1/2, recall 1/1, F1 0.67. It cites 4 transactions, 3 of them among the 4 evidence "
        "transactions: overlap 3/5 = 0.6."),
        "",
    ]
    return "\n".join(lines)
