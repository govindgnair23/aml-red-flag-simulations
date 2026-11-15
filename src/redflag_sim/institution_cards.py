"""Cards meet the institution profile: what a card can't run here, and settings it can.

Parent-side only. The profile never changes a card (R79): these functions read a card and a
profile and say what the pipeline should avoid; nothing here reaches a detector or its author.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from redflag_sim.cards import Card
from redflag_sim.world.codes import CODES
from redflag_sim.world.institution import CUSTOMER_TYPES, PLAIN_NAMES, Profile, dollars
from redflag_sim.world.money import to_cents


def code_values(card: Card) -> dict[str, list[str]]:
    """Categorical dimensions whose values are all transaction codes: name -> values."""
    out = {}
    for d in card.variation_dimensions:
        values = list(d.values or ())
        if values and all(isinstance(v, str) and v in CODES for v in values):
            out[d.name] = values
    return out


def fallback_settings(card: Card, profile: Profile) -> list[dict[str, Any]]:
    """Settings to try when a positive's own defaults can't be built here.

    One vector per offered value of each code-valued categorical dimension, in card order
    (the rest is left to the example's defaults).
    """
    return [{name: v} for name, values in code_values(card).items() for v in values if v in profile.offered]


def _measure_code(card: Card, name: str) -> str | None:
    try:
        d = card.dimension(name)
    except (KeyError, ValueError):
        return None
    code = (d.measure or {}).get("code")
    return code if code in CODES else None


def _amount_cap(profile: Profile, code: str, customer_type: str) -> tuple[Decimal, str] | None:
    """The tightest cap one posting of ``code`` meets for this customer type, and its words."""
    limit = profile.limit(code, customer_type)
    caps = []
    if limit.per_transaction is not None:
        caps.append((limit.per_transaction, "per transaction"))
    if limit.daily is not None:
        caps.append((limit.daily, "a day per account"))
    return min(caps, key=lambda c: c[0]) if caps else None


def variant_forbidden(card: Card, profile: Profile, settings: Mapping[str, Any]) -> str | None:
    """Why the institution can't build these settings at all (``None`` when it can).

    Decided from the card and the profile only, never from what a script reports:

    - a setting names a transaction type that isn't offered;
    - a setting varies a dimension measured on a type that isn't offered;
    - an amount setting on one type is over that type's per-transaction or daily limit for
      every customer type (no customer here could make even one such posting).
    """
    for name, value in settings.items():
        if isinstance(value, str) and value in CODES and value not in profile.offered:
            return f"{PLAIN_NAMES[value]} ({value}) is not offered at this institution"
        code = _measure_code(card, name)
        if code is not None and code not in profile.offered:
            return f"{name} counts {PLAIN_NAMES[code]} ({code}), which is not offered at this institution"
    for name, value in settings.items():
        code = _measure_code(card, name)
        if code is None or (card.dimension(name).measure or {}).get("stat") != "amount":
            continue
        numbers = value if isinstance(value, list | tuple) else [value]
        numbers = [v for v in numbers if isinstance(v, int | float) and not isinstance(v, bool)]
        if not numbers:
            continue
        amount = to_cents(max(numbers))
        caps = [_amount_cap(profile, code, t) for t in CUSTOMER_TYPES]
        if all(cap is not None and amount > cap[0] for cap in caps):
            cap, words = min((c for c in caps if c is not None), key=lambda c: c[0])
            return (f"{name} {dollars(amount)} is over the {dollars(cap)} {words} limit on "
                    f"{PLAIN_NAMES[code]} ({code}) for every customer type")
    return None

