"""Which segments a red flag fits: by the activity kinds its conditions count (R94).

Cards carry no customer-type constraint, so fit is by activity only. Each condition can
count some alternative transaction codes (``institution_cards._condition_codes``); it is
met by **any one** of them. A segment fits a card when, for every condition that names
codes, its normal activity generates at least one of them, so the red flag's activity
sits among peers who do the same kind of thing.

``"FOREIGN"`` joins a condition's alternatives only when one of its dimensions' measures
sets a non-US ``counterparty_country``. Such a *foreign* condition is met only by one of its
codes generated with a counterparty abroad (``SegmentTemplate.foreign_codes``): foreign activity
in another direction, or in another code, doesn't meet it. ``condition_met`` is the one
predicate fit, the allocator, the run gate's widening offers and the drafting notes use.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from redflag_sim.cards import Card
from redflag_sim.cards.scope import CODE_WORDS
from redflag_sim.institution_cards import _condition_codes
from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.segments.vocabulary import SETTINGS
from redflag_sim.world.codes import CODES

if TYPE_CHECKING:
    from redflag_sim.world.institution import Profile

__all__ = ["FOREIGN", "KIND_WORDS", "activity_kinds", "condition_kinds", "condition_met", "fits", "kind_words",
           "makeable_kinds", "missing_kinds", "supported"]

FOREIGN = "FOREIGN"
KIND_WORDS = {**CODE_WORDS, FOREIGN: "payments to or from other countries"}


def _foreign(card: Card, condition_id: str) -> bool:
    for d in card.variation_dimensions:
        if not d.measure or not any(ref.partition(".")[0] == condition_id for ref in d.params):
            continue
        country = d.measure.get("counterparty_country")
        values = country if isinstance(country, list | tuple) else [country]
        if any(isinstance(v, str) and v and v != "US" for v in values):
            return True
    return False


def _kinds(card: Card, condition_id: str) -> frozenset[str]:
    codes = set(_condition_codes(card, condition_id))
    if codes and _foreign(card, condition_id):
        codes.add(FOREIGN)
    return frozenset(codes)


def condition_kinds(card: Card) -> list[frozenset[str]]:
    """Per condition (card order), the alternative kinds it can count; empty means it names none."""
    return [_kinds(card, c.id) for c in card.conditions]


def activity_kinds(card: Card) -> frozenset[str]:
    """Every kind any condition can count (only to tell the drafting agent what to include)."""
    out: set[str] = set()
    for kinds in condition_kinds(card):
        out |= kinds
    return frozenset(out)


def makeable_kinds(customer_type: str, institution: Profile) -> frozenset[str]:
    """Kinds some setting of this customer type can generate at this institution (``FOREIGN`` always
    counts; a code only when the institution offers it). The one rule for what drafting can add."""
    out: set[str] = set()
    for setting in SETTINGS.values():
        if customer_type in setting.customer_types:
            out |= {k for k in setting.kinds if k == FOREIGN or k in institution.offered}
    return frozenset(out)


def _makeable_foreign(customer_type: str, institution: Profile) -> frozenset[str]:
    """Codes some setting of this customer type can generate abroad at this institution."""
    out: set[str] = set()
    for setting in SETTINGS.values():
        if customer_type in setting.customer_types and FOREIGN in setting.kinds:
            out |= {k for k in setting.kinds if k != FOREIGN and k in institution.offered}
    return frozenset(out)


def supported(card: Card, template: SegmentTemplate, condition_id: str) -> frozenset[str]:
    """The condition's codes the template's normal activity generates as the condition counts them
    (abroad, for a foreign condition)."""
    codes = frozenset(_condition_codes(card, condition_id))
    if _foreign(card, condition_id):
        return codes & template.foreign_codes()
    return codes & template.kinds()


def condition_met(card: Card, template: SegmentTemplate, condition_id: str) -> bool:
    """Whether the template's normal activity generates something the condition counts."""
    return not _kinds(card, condition_id) or bool(supported(card, template, condition_id))


def missing_kinds(card: Card, template: SegmentTemplate, institution: Profile) -> tuple[str, ...]:
    """Kinds the template would need for the card to fit, among those its customer type's settings
    can make at this institution (code order, then ``FOREIGN``); empty when it fits or can't be
    widened to fit."""
    makeable = makeable_kinds(template.customer_type, institution)
    abroad = _makeable_foreign(template.customer_type, institution)
    missing: set[str] = set()
    for condition in card.conditions:
        if condition_met(card, template, condition.id):
            continue
        codes = frozenset(_condition_codes(card, condition.id))
        if _foreign(card, condition.id):
            addable = codes & abroad
            if not addable:
                return ()
            missing |= addable | {FOREIGN}
        else:
            addable = codes & makeable
            if not addable:
                return ()
            missing |= addable
    return tuple(k for k in (*CODES, FOREIGN) if k in missing)


def kind_words(kinds: Iterable[str]) -> list[str]:
    """Plain words for activity kinds, in code order (e.g. "cash deposits at a teller")."""
    wanted = set(kinds)
    return [KIND_WORDS[k] for k in (*CODES, FOREIGN) if k in wanted]


def _words(kinds: Iterable[str]) -> str:
    words = kind_words(kinds)
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} or {words[-1]}"


def fits(card: Card, template: SegmentTemplate) -> list[str]:
    """Plain reasons the card doesn't fit the template, one per unmet condition; empty means it fits."""
    reasons = []
    for condition in card.conditions:
        if condition_met(card, template, condition.id):
            continue
        kinds = _kinds(card, condition.id)
        if FOREIGN in kinds:
            codes = kinds - {FOREIGN}
            reasons.append(f"{template.name} customers have no {_words(codes)} to or from other countries in "
                           "their normal activity.")
        else:
            reasons.append(f"{template.name} customers have no {_words(kinds)} in their normal activity.")
    return list(dict.fromkeys(reasons))
