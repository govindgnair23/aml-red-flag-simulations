"""Intake: pasted text or an uploaded advisory becomes triaged red flags and draft cards."""

from redflag_sim.intake.author import IntakeItem, author_card, author_cards
from redflag_sim.intake.extract import (
    Statement,
    delimit_untrusted,
    pdf_pages,
    split_statements,
)

__all__ = [
    "IntakeItem",
    "Statement",
    "author_card",
    "author_cards",
    "delimit_untrusted",
    "pdf_pages",
    "split_statements",
]
