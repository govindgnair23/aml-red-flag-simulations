"""Transaction codes, their direction and their channel."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Direction = Literal["credit", "debit"]

#: Channels that happen at a teller window and therefore carry a branch and branch hours.
BRANCH_CHANNELS = frozenset({"CASH"})


@dataclass(frozen=True)
class TxnCode:
    code: str
    direction: Direction
    channel: str


_CODES = [
    TxnCode("CASH_DEPOSIT", "credit", "CASH"),
    TxnCode("CASH_WITHDRAWAL", "debit", "CASH"),
    TxnCode("ATM_WITHDRAWAL", "debit", "ATM"),
    TxnCode("CHECK_DEPOSIT", "credit", "CHECK"),
    TxnCode("WIRE_IN", "credit", "WIRE"),
    TxnCode("WIRE_OUT", "debit", "WIRE"),
    TxnCode("ACH_CREDIT", "credit", "ACH"),
    TxnCode("ACH_DEBIT", "debit", "ACH"),
    TxnCode("PAYROLL", "credit", "ACH"),
    TxnCode("BILL_PAY", "debit", "ONLINE"),
    TxnCode("CARD_PURCHASE", "debit", "CARD"),
    TxnCode("P2P_IN", "credit", "P2P"),
    TxnCode("P2P_OUT", "debit", "P2P"),
    TxnCode("INTERNAL_TRANSFER_IN", "credit", "INTERNAL"),
    TxnCode("INTERNAL_TRANSFER_OUT", "debit", "INTERNAL"),
]

CODES: dict[str, TxnCode] = {c.code: c for c in _CODES}
