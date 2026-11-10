"""A detector hit and its validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

HIT_FIELDS = ("customer_ids", "account_ids", "txn_ids", "window_start", "window_end", "explanation")


class HitValidationError(ValueError):
    """A detector returned a row that is not a valid Hit."""


@dataclass(frozen=True)
class Hit:
    flag_id: str
    customer_ids: tuple[str, ...]
    account_ids: tuple[str, ...]
    txn_ids: tuple[str, ...]
    window_start: datetime
    window_end: datetime
    explanation: str


def _ids(index: int, name: str, value: Any) -> tuple[str, ...]:
    if not isinstance(value, list | tuple) or not all(isinstance(v, str) for v in value):
        raise HitValidationError(f"hit {index}: {name} must be a list of strings, got {value!r}")
    return tuple(value)


def _when(index: int, name: str, value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        raise HitValidationError(f"hit {index}: {name} is not a timestamp: {value!r}") from None


def to_hit(index: int, row: Any, flag_id: str, known_txn_ids: set[str] | None = None) -> Hit:
    """Validate one detector row and turn it into a Hit."""
    if not isinstance(row, dict):
        raise HitValidationError(f"hit {index}: expected a mapping, got {type(row).__name__}")
    missing = [f for f in HIT_FIELDS if f not in row]
    if missing:
        raise HitValidationError(
            f"hit {index}: missing column(s) {missing}; a hit needs {list(HIT_FIELDS)}"
        )
    txn_ids = _ids(index, "txn_ids", row["txn_ids"])
    if not txn_ids:
        raise HitValidationError(f"hit {index}: txn_ids is empty; a hit must cite evidence")
    if known_txn_ids is not None:
        unknown = [t for t in txn_ids if t not in known_txn_ids]
        if unknown:
            raise HitValidationError(f"hit {index}: unknown txn_id(s) {unknown[:5]}")
    start = _when(index, "window_start", row["window_start"])
    end = _when(index, "window_end", row["window_end"])
    if (start.tzinfo is None) != (end.tzinfo is None):
        raise HitValidationError(f"hit {index}: window_start and window_end mix naive and aware times")
    if end < start:
        raise HitValidationError(f"hit {index}: window_end {end} is before window_start {start}")
    return Hit(
        flag_id=flag_id,
        customer_ids=_ids(index, "customer_ids", row["customer_ids"]),
        account_ids=_ids(index, "account_ids", row["account_ids"]),
        txn_ids=txn_ids,
        window_start=start,
        window_end=end,
        explanation=str(row["explanation"]),
    )
