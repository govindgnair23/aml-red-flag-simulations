"""Measure realized variation settings from an exported world's evidence postings.

The sweep asks an example for settings (e.g. ``n_deposits = 2``); the script records
what it claims to have used; this module measures what was actually built, from the
exported CSVs, so the expected verdict never rests on the script's word.

A measure is ``{"stat": <stat>, "code": <optional code>, "direction": <optional>,
"scope": <optional>}`` over the evidence-tagged transactions (``Card.measure_for`` adds the
condition's confirmed scope). Results per dimension ``name``:

- ``count``, ``distinct_accounts``, ``distinct_branches``, ``distinct_branch_states``: int
- ``span_days``: calendar days from the first to the last posting, inclusive; also
  ``<name>_hours`` (hours between first and last timestamp), ``<name>_start_time`` and
  ``<name>_end_time`` (``HH:MM`` of the first and last posting)
- ``amount``: the amount when all are equal, else ``[min, max]``; also ``<name>_values``
  (every distinct amount), for ``multiple_of`` thresholds
- ``codes``: the code when there is one, else the sorted list
- ``debit_credit_ratio``: evidence debits / evidence credits, 4 decimals
- ``outflow_delay_days``: days from the last evidence credit to the last evidence debit

A stat with no matching postings gives ``None``.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any


def select_rows(rows: Iterable[Mapping[str, str]], spec: Mapping[str, Any]) -> list[Mapping[str, str]]:
    """The rows a measure covers: optionally only one ``code`` and/or ``direction``.

    A ``scope`` (``{"direction": ..., "codes": [...]}``, the confirmed scope of the condition
    the dimension varies) keeps, of the rows moving in that direction, only those codes;
    rows moving the other way are not affected (e.g. scoped debits over all deposits).
    """
    scope = spec.get("scope") or {}
    codes = set(scope.get("codes") or ())
    return [
        r for r in rows
        if spec.get("code") in (None, r["code"]) and spec.get("direction") in (None, r["direction"])
        and (not codes or r["direction"] != scope.get("direction") or r["code"] in codes)
    ]


def read_csv(path: Path) -> list[dict[str, str]]:
    return _read(path)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def evidence_rows(world_dir: Path | str) -> list[dict[str, str]]:
    """The evidence-tagged transactions of an exported world, in ledger order."""
    world_dir = Path(world_dir)
    tagged = {row["txn_id"] for row in _read(world_dir / "answer" / "evidence.csv")}
    return [r for r in _read(world_dir / "observable" / "transactions.csv") if r["txn_id"] in tagged]


def branch_states(world_dir: Path | str) -> dict[str, str]:
    return {r["branch_id"]: r["state"] for r in _read(Path(world_dir) / "observable" / "branches.csv")}


def _ts(row: Mapping[str, str]) -> datetime:
    return datetime.fromisoformat(row["ts"])  # naive local time, per the export contract


def _number(value: Decimal) -> float | int:
    return int(value) if value == value.to_integral_value() else float(value)


def measure(
    name: str,
    spec: Mapping[str, Any],
    rows: list[dict[str, str]],
    states: Mapping[str, str],
) -> dict[str, Any]:
    """Measure one dimension; returns ``{name: value, ...}`` (plus extras for ``span_days``)."""
    stat = spec["stat"]
    selected = select_rows(rows, spec)
    if stat == "debit_credit_ratio":
        credits = sum((Decimal(r["amount"]) for r in selected if r["direction"] == "credit"), Decimal(0))
        debits = sum((Decimal(r["amount"]) for r in selected if r["direction"] == "debit"), Decimal(0))
        return {name: round(float(debits / credits), 4) if credits else None}
    if stat == "outflow_delay_days":
        credits = [_ts(r) for r in selected if r["direction"] == "credit"]
        debits = [_ts(r) for r in selected if r["direction"] == "debit"]
        if not credits or not debits:
            return {name: None}
        return {name: round((max(debits) - max(credits)).total_seconds() / 86_400, 3)}
    if not selected:
        return {name: None}
    if stat == "count":
        return {name: len(selected)}
    if stat == "distinct_accounts":
        return {name: len({r["account_id"] for r in selected})}
    if stat == "distinct_branches":
        return {name: len({r["branch_id"] for r in selected if r["branch_id"]})}
    if stat == "distinct_branch_states":
        return {name: len({states[r["branch_id"]] for r in selected if r["branch_id"]})}
    if stat == "codes":
        codes = sorted({r["code"] for r in selected})
        return {name: codes[0] if len(codes) == 1 else codes}
    if stat == "amount":
        amounts = [Decimal(r["amount"]) for r in selected]
        lo, hi = min(amounts), max(amounts)
        return {
            name: _number(lo) if lo == hi else [_number(lo), _number(hi)],
            f"{name}_values": [_number(a) for a in sorted(set(amounts))],
        }
    if stat == "span_days":
        times = sorted(_ts(r) for r in selected)
        first, last = times[0], times[-1]
        return {
            name: (last.date() - first.date()).days + 1,
            f"{name}_hours": round((last - first).total_seconds() / 3600, 2),
            f"{name}_start_time": first.strftime("%H:%M"),
            f"{name}_end_time": last.strftime("%H:%M"),
        }
    raise ValueError(f"unknown measure stat {stat!r}")


def measure_rows(
    dimensions: Iterable[tuple[str, Mapping[str, Any]]],
    rows: list[dict[str, str]],
    states: Mapping[str, str],
) -> dict[str, Any]:
    """Measure every ``(name, measure)`` pair over the given transaction rows."""
    out: dict[str, Any] = {}
    for name, spec in dimensions:
        out.update(measure(name, spec, rows, states))
    return out


def realized_settings(
    dimensions: Iterable[tuple[str, Mapping[str, Any]]], world_dir: Path | str
) -> dict[str, Any]:
    """Measure every ``(name, measure)`` pair on an exported world's evidence postings."""
    return measure_rows(dimensions, evidence_rows(world_dir), branch_states(world_dir))


def transaction_rows(world_dir: Path | str, txn_ids: Iterable[str]) -> list[dict[str, str]]:
    """The given transactions of an exported world (e.g. those a detector cited), in ledger order."""
    wanted = set(txn_ids)
    return [r for r in _read(Path(world_dir) / "observable" / "transactions.csv") if r["txn_id"] in wanted]
