"""Cards meet the institution profile: what a card can't run here, and settings it can.

Parent-side only. The profile never changes a card (R79): these functions read a card and a
profile and say what the pipeline should avoid; nothing here reaches a detector or its author.
"""

from __future__ import annotations

from typing import Any

from redflag_sim.cards import Card
from redflag_sim.world.codes import CODES
from redflag_sim.world.institution import Profile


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
