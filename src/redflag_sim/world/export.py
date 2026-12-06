"""Export a built world as observable CSVs plus a separate evidence file.

Layout::

    <out_dir>/observable/{customers,accounts,transactions,branches}.csv   # shareable
    <out_dir>/answer/evidence.csv                                         # never shared
    <out_dir>/answer/settings.json     intervention name -> declared settings (never shared)
    <out_dir>/answer/institution.json  the institution profile the world was built under
    <out_dir>/answer/true_profiles.json  customer_id -> true profile (profiled worlds only)

Nothing about evidence, roles or internal draw keys reaches ``observable/``.
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from redflag_sim.world.core import World, WorldInvariantError
from redflag_sim.world.institution import Profile

COLUMNS: dict[str, tuple[str, ...]] = {
    "customers": (
        "customer_id", "type", "name", "occupation_or_industry", "onboarded_date", "country",
        "expected_monthly_volume",
    ),
    "accounts": (
        "account_id", "customer_id", "product", "opened_date", "opening_balance", "currency",
        "branch_id",
    ),
    "transactions": (
        "txn_id", "account_id", "ts", "direction", "amount", "currency", "code", "channel",
        "counterparty_name", "counterparty_account", "counterparty_country", "branch_id", "memo",
    ),
    "branches": ("branch_id", "city", "state", "country"),
}

#: DuckDB column types for loading the observable tables.
DUCKDB_TYPES: dict[str, dict[str, str]] = {
    "customers": {"onboarded_date": "DATE", "expected_monthly_volume": "DECIMAL(18,2)"},
    "accounts": {"opened_date": "DATE", "opening_balance": "DECIMAL(18,2)"},
    "transactions": {"ts": "TIMESTAMP", "amount": "DECIMAL(18,2)"},
    "branches": {},
}

#: ``tag`` is the intervention's evidence tag: a flag id when the script passes one, else "evidence".
EVIDENCE_COLUMNS = ("txn_id", "tag")


@dataclass(frozen=True)
class ExportPaths:
    observable_dir: Path
    evidence: Path
    settings: Path | None = None


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    return str(value)


def _rows(objects: Iterable[Any], columns: Sequence[str]) -> list[list[str]]:
    return [[_cell(getattr(obj, col)) for col in columns] for obj in objects]


def _write(path: Path, columns: Sequence[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


#: The guard's fixed word for evidence; tags that are this word get no plain-name phrase.
EVIDENCE_WORD = "evidence"


def _vocabulary() -> tuple[str, ...]:
    """Ordinary text the world itself writes or declares: a phrase found in it can't be guarded."""
    from redflag_sim.segments.vocabulary import INDUSTRIES, OCCUPATIONS
    from redflag_sim.world.institution import PLAIN_NAMES
    from redflag_sim.world.rules import MERCHANTS

    return tuple(v.lower() for v in (*INDUSTRIES, *OCCUPATIONS, *MERCHANTS, *PLAIN_NAMES.values(), "payroll"))


def _phrase(text: str) -> re.Pattern[str]:
    words = [re.escape(w) for w in text.split()]
    return re.compile(r"(?<![a-z0-9])" + r"[\s_\-]+".join(words) + r"(?![a-z0-9])")


def leak_phrases(tags: Iterable[str]) -> tuple[set[str], dict[str, str]]:
    """The plain-language names of red flag ids (``rf_cash_structuring`` -> ``cash structuring``).

    Returns the phrases to guard and, separately, the ones that are ordinary vocabulary (an
    industry, occupation, merchant or transaction name the world writes itself): guarding
    those would refuse ordinary rows, so they are reported instead (tag -> phrase).
    """
    vocabulary = _vocabulary()
    phrases: set[str] = set()
    collisions: dict[str, str] = {}
    for tag in sorted(set(tags)):
        phrase = " ".join(tag.lower().removeprefix("rf_").replace("_", " ").split())
        if not phrase or phrase == EVIDENCE_WORD:
            continue
        if any(_phrase(phrase).search(v) for v in vocabulary):
            collisions[tag] = phrase
        else:
            phrases.add(phrase)
    return phrases, collisions


def _check_no_leak(
    tables: dict[str, list[list[str]]], tags: set[str], *, private: Iterable[str] = (),
) -> None:
    """Refuse any observable value holding an evidence tag or flag id, a flag's plain-language
    name (case-insensitive, as a phrase) or a ``private`` token (e.g. a pinned profile id)."""
    needles = {t.lower() for t in tags} | {EVIDENCE_WORD} | {p.lower() for p in private if p}
    phrases, _ = leak_phrases(tags)
    patterns = [(p, _phrase(p)) for p in sorted(phrases)]
    for table, rows in tables.items():
        for row in rows:
            for cell in row:
                lowered = cell.lower()
                for needle in needles:
                    if needle in lowered:
                        raise WorldInvariantError(
                            f"observable {table}.csv would leak {needle!r} in value {cell!r}"
                        )
                for phrase, pattern in patterns:
                    if pattern.search(lowered):
                        raise WorldInvariantError(
                            f"observable {table}.csv would leak the red flag name {phrase!r} in value {cell!r}"
                        )


def export(world: World, out_dir: Path | str) -> ExportPaths:
    """Write the observable tables and the evidence file for a built world."""
    ledger = world.build()
    out = Path(out_dir)
    observable_dir = out / "observable"
    answer_dir = out / "answer"
    observable_dir.mkdir(parents=True, exist_ok=True)
    answer_dir.mkdir(parents=True, exist_ok=True)

    tables = {
        "customers": _rows(world.customers, COLUMNS["customers"]),
        "accounts": _rows(world.accounts, COLUMNS["accounts"]),
        "transactions": _rows(ledger, COLUMNS["transactions"]),
        "branches": _rows(world.branches, COLUMNS["branches"]),
    }
    tags = {t.evidence for t in ledger if t.evidence}
    _check_no_leak(tables, tags, private=[p.profile_id for p in world.true_profiles.values()])
    for table, rows in tables.items():
        _write(observable_dir / f"{table}.csv", COLUMNS[table], rows)

    evidence_path = answer_dir / "evidence.csv"
    _write(evidence_path, EVIDENCE_COLUMNS, [[t.txn_id, t.evidence] for t in ledger if t.evidence])
    settings_path = answer_dir / "settings.json"
    settings = {iv.name: iv.settings for iv in world.interventions}
    settings_path.write_text(json.dumps(settings, indent=2, sort_keys=True), encoding="utf-8")
    write_institution_record(world.institution, answer_dir)
    if world.true_profiles:  # only profiled worlds: other exports stay byte-identical
        profiles = {cid: p.to_dict() for cid, p in world.true_profiles.items()}
        (answer_dir / "true_profiles.json").write_text(json.dumps(profiles, indent=2, sort_keys=True),
                                                       encoding="utf-8")
    return ExportPaths(observable_dir=observable_dir, evidence=evidence_path, settings=settings_path)


def write_institution_record(profile: Profile, answer_dir: Path) -> Path:
    """``answer/institution.json``: version, hash and full content of the profile (R77).

    Inside the sandbox this file is the script's word; the parent rewrites it after its re-check.
    """
    path = Path(answer_dir) / "institution.json"
    record = {"version": profile.version, "sha256": profile.sha256(), "profile": profile.to_dict()}
    path.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    return path
