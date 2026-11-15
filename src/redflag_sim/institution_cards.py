"""Cards meet the institution profile: what a card can't run here, and settings it can.

Parent-side only. The profile never changes a card (R79): these functions read a card and a
profile and say what the pipeline should avoid; nothing here reaches a detector or its author.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from redflag_sim.cards import Card
from redflag_sim.cards.scope import CODE_WORDS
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


def _condition_codes(card: Card, condition_id: str) -> set[str]:
    """The codes a condition can count: its scope's codes, else its linked dimensions' measures."""
    scope = card.scope_of(condition_id)
    if scope is not None and scope.codes:
        return set(scope.codes)
    codes: set[str] = set()
    for d in card.variation_dimensions:
        if not d.measure or not any(ref.partition(".")[0] == condition_id for ref in d.params):
            continue
        code, direction = d.measure.get("code"), d.measure.get("direction")
        if code:
            codes.add(code)
        elif direction:
            codes |= {c for c, spec in CODES.items() if spec.direction == direction}
    if not codes and scope is not None and scope.direction:
        codes = {c for c, spec in CODES.items() if spec.direction == scope.direction}
    return codes


def unrunnable(card: Card, profile: Profile) -> list[str]:
    """Plain reasons the card can't run here: a condition every type of which is switched off (R80)."""
    reasons = []
    for i, condition in enumerate(card.conditions, start=1):
        codes = _condition_codes(card, condition.id)
        if codes and not codes & profile.offered:
            kinds = ", ".join(CODE_WORDS[c] for c in CODES if c in codes)
            reasons.append(f"Condition {i} counts only {kinds}, which this institution doesn't offer.")
    return reasons


def range_conflicts(card: Card, profile: Profile) -> list[str]:
    """Warnings for amount ranges that run past a limit. Episodes avoid those values; the card is
    unchanged (the profile never shapes a card, which the detector author sees)."""
    out = []
    for d in card.variation_dimensions:
        code = (d.measure or {}).get("code")
        if d.range is None or (d.measure or {}).get("stat") != "amount" or code not in profile.offered:
            continue
        top = to_cents(d.range[1])
        name = CODE_WORDS[code]
        per_txn = [profile.limit(code, t).per_transaction for t in CUSTOMER_TYPES]
        daily = [profile.limit(code, t).daily for t in CUSTOMER_TYPES]
        capped_txn = [c for c in per_txn if c is not None and top > c]
        if capped_txn:
            out.append(f"{d.name} goes up to {dollars(top)}, over the {dollars(min(capped_txn))} per transaction "
                       f"limit on {name}. Episodes at this institution will avoid those amounts.")
        elif all(c is not None and top > c for c in daily):
            cap = min(c for c in daily if c is not None)
            out.append(f"{d.name} goes up to {dollars(top)}, over the {dollars(cap)} a day per account limit on "
                       f"{name} for every customer type. Episodes at this institution will avoid those amounts.")
    return out
