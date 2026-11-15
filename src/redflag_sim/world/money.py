"""Money amounts: ``Decimal`` rounded half up to cents."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")


def to_cents(raw: Any) -> Decimal:
    """Quantize to cents, rounding half up (9999.995 → 10000.00)."""
    value = raw if isinstance(raw, Decimal) else Decimal(str(raw))
    return value.quantize(CENT, rounding=ROUND_HALF_UP)
