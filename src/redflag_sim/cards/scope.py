"""Which transactions an aggregate condition counts (R62), in plain words for the checklist.

A scope names a direction (money coming in or going out) and the transaction codes of that
direction that count. Codes are never shown to the user: the Meaning page shows
``CODE_WORDS`` instead.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from redflag_sim.world.codes import CODES

if TYPE_CHECKING:
    from redflag_sim.cards.schema import Card

DIRECTIONS = ("credit", "debit")
DIRECTION_WORDS = {"credit": "money coming in", "debit": "money leaving the account"}

#: Plain labels for every transaction code, as the Meaning checklist shows them.
CODE_WORDS = {
    "CASH_DEPOSIT": "cash deposits at a teller",
    "CHECK_DEPOSIT": "check deposits",
    "WIRE_IN": "wires received",
    "ACH_CREDIT": "electronic payments received (ACH)",
    "PAYROLL": "salary",
    "P2P_IN": "person-to-person payments received",
    "INTERNAL_TRANSFER_IN": "transfers from the customer's own other accounts",
    "CASH_WITHDRAWAL": "cash withdrawals at a teller",
    "ATM_WITHDRAWAL": "ATM withdrawals",
    "WIRE_OUT": "wires sent",
    "ACH_DEBIT": "direct debits (ACH)",
    "BILL_PAY": "bills and rent paid online",
    "CARD_PURCHASE": "card purchases",
    "P2P_OUT": "person-to-person payments sent",
    "INTERNAL_TRANSFER_OUT": "transfers to the customer's own other accounts",
}
assert set(CODE_WORDS) == set(CODES), "every transaction code needs a plain label"


def codes_for(direction: str) -> tuple[str, ...]:
    """Every code of one direction, in the checklist's order."""
    return tuple(c for c in CODE_WORDS if CODES[c].direction == direction)


def code_words(codes: tuple[str, ...] | list[str]) -> str:
    """Codes as a plain list, e.g. "wires sent, ATM withdrawals and card purchases"."""
    words = [CODE_WORDS.get(c, c) for c in codes]
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def measured_codes(card: Card) -> set[str]:
    """Transaction codes the card's measured dimensions read (no code filter: every code)."""
    codes: set[str] = set()
    for d in card.variation_dimensions:
        if not d.measure:
            continue
        code, direction = d.measure.get("code"), d.measure.get("direction")
        if code:
            codes.add(code)
        elif direction:
            codes |= {c for c, spec in CODES.items() if spec.direction == direction}
        else:
            codes |= set(CODES)
    return codes
