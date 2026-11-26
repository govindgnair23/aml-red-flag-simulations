"""A small run bundle on disk, laid out like ``stage_b.bundle`` writes it (no pipeline)."""

from __future__ import annotations

from pathlib import Path


def write_fake_bundle(root: Path) -> Path:
    files = {
        "observable/customers.csv": "customer_id\nC1\n",
        "observable/accounts.csv": "account_id\nA1\n",
        "observable/transactions.csv": "txn_id\nT1\n",
        "observable/branches.csv": "branch_id\nB1\n",
        "observable/data_dictionary.md": "# Data dictionary\n",
        "investigator/episode_001/customers.csv": "customer_id\nC1\n",
        "investigator/episode_001/candidates.md": "# Candidate red flags\n",
        "answer/ground_truth.csv": "episode_id,flag_id\nepisode_001,rf_x\n",
        "answer/HOW_TO_EVALUATE.md": "# How to evaluate\n",
        "answer/answer_key.csv": "episode_id\n",
        "scripts/episode_001.py": "SEED = 1\n",
        "manifest.json": "{}\n",
        "report.md": "# Report\n",
    }
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root
