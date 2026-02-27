"""Transaction construction and temporal transformation tools."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any

import numpy as np

_TRANSACTION_ID_FIELDS = (
    "from_account_id",
    "to_account_id",
    "amount",
    "timestamp",
    "channel",
    "transaction_type",
)


def _parse_timestamp(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    return datetime.fromisoformat(normalized)


def _format_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        return value.isoformat()
    return value.isoformat().replace("+00:00", "Z")


def _transaction_id(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return f"txn_{digest}"


def _refresh_transaction_id(txn: dict[str, Any]) -> None:
    payload = {field: txn.get(field) for field in _TRANSACTION_ID_FIELDS}
    txn["id"] = _transaction_id(payload)


def create_transaction(
    from_account_id: str | None,
    to_account_id: str | None,
    amount: float,
    timestamp: str,
    channel: str,
    transaction_type: str,
) -> dict[str, Any]:
    """Create a deterministic transaction record from explicit fields."""
    if from_account_id is None and to_account_id is None:
        raise ValueError("at least one of from_account_id or to_account_id must be set")
    if amount <= 0:
        raise ValueError("amount must be > 0")

    _ = _parse_timestamp(timestamp)

    payload = {
        "from_account_id": from_account_id,
        "to_account_id": to_account_id,
        "amount": float(amount),
        "timestamp": timestamp,
        "channel": channel,
        "transaction_type": transaction_type,
    }
    _refresh_transaction_id(payload)
    return payload


def apply_temporal_pattern(
    txns: list[dict[str, Any]],
    pattern: str,
    params: dict[str, Any],
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Rewrite transaction timestamps following a deterministic temporal pattern."""
    if not txns:
        return []

    rng = np.random.default_rng(seed)
    pattern_normalized = pattern.strip().lower()
    updated = deepcopy(txns)

    base_start = params.get("start")
    if base_start is None:
        base_start = min(str(txn["timestamp"]) for txn in txns)
    start_dt = _parse_timestamp(str(base_start))

    if pattern_normalized == "sequential":
        min_gap = int(params.get("min_gap_minutes", 10))
        max_gap = int(params.get("max_gap_minutes", 60))
        if min_gap > max_gap:
            raise ValueError("min_gap_minutes must be <= max_gap_minutes")
        current = start_dt
        for txn in updated:
            txn["timestamp"] = _format_timestamp(current)
            gap = int(rng.integers(min_gap, max_gap + 1))
            current = current + timedelta(minutes=gap)

    elif pattern_normalized == "clustered":
        cluster_count = max(1, int(params.get("cluster_count", 2)))
        window_minutes = max(1, int(params.get("window_minutes", 120)))
        cluster_starts = [
            start_dt + timedelta(minutes=int(rng.integers(0, window_minutes * cluster_count)))
            for _ in range(cluster_count)
        ]
        cluster_starts.sort()
        for index, txn in enumerate(updated):
            cluster = cluster_starts[index % cluster_count]
            jitter = int(rng.integers(0, window_minutes + 1))
            txn["timestamp"] = _format_timestamp(cluster + timedelta(minutes=jitter))

    elif pattern_normalized == "random":
        end_raw = params.get("end")
        if end_raw is None:
            end_raw = (start_dt + timedelta(days=1)).isoformat()
        end_dt = _parse_timestamp(str(end_raw))
        if end_dt <= start_dt:
            raise ValueError("end must be later than start for random pattern")
        horizon_seconds = int((end_dt - start_dt).total_seconds())
        draws = sorted(int(rng.integers(0, horizon_seconds + 1)) for _ in updated)
        for txn, offset in zip(updated, draws, strict=True):
            txn["timestamp"] = _format_timestamp(start_dt + timedelta(seconds=offset))

    elif pattern_normalized == "periodic":
        interval_minutes = max(1, int(params.get("interval_minutes", 60)))
        jitter_minutes = max(0, int(params.get("jitter_minutes", 0)))
        for index, txn in enumerate(updated):
            base = start_dt + timedelta(minutes=index * interval_minutes)
            jitter = int(rng.integers(-jitter_minutes, jitter_minutes + 1)) if jitter_minutes else 0
            txn["timestamp"] = _format_timestamp(base + timedelta(minutes=jitter))

    else:
        raise ValueError(
            "Unsupported temporal pattern. Expected one of sequential, clustered, random, periodic"
        )

    for txn in updated:
        _refresh_transaction_id(txn)

    return updated
