"""The card as a plain-language sentence, with its parameters marked as editable fields.

Each condition's ``template`` (e.g. "at least {min_count} deposits") becomes a line of
segments: plain text and ``ParamField``s. The app shows the fields as inputs, each
with its "why"; ``render_text`` gives the same sentence as one string.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass

from redflag_sim.cards.schema import Card, Param


_UNIT_AFTER_DAYS = re.compile(r"^\s+(calendar\s+days?|days?|hours?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class ParamField:
    ref: str  # "<condition>.<name>"
    param: Param
    display: str


@dataclass(frozen=True)
class Line:
    condition_id: str
    segments: tuple[str | ParamField, ...]

    @property
    def text(self) -> str:
        return "".join(s if isinstance(s, str) else s.display for s in self.segments)

    @property
    def fields(self) -> tuple[ParamField, ...]:
        return tuple(s for s in self.segments if isinstance(s, ParamField))


def _number(value: float) -> str:
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}"


def format_value(p: Param) -> str:
    """A parameter's value as the user reads it, e.g. "$10,000", "80%", "5 calendar days"."""
    if p.unit == "usd" and p.comparison == "multiple_of" and p.tolerance:
        slack = p.value * p.tolerance
        return f"${_number(p.value)} (or within {_number(p.tolerance * 100)}% of it: ±${_number(slack)})"
    if p.unit == "usd":
        return f"${_number(p.value)}"
    if p.unit == "ratio":
        return f"{_number(p.value * 100)}%"
    if p.unit == "days":
        if p.semantics == "calendar_days":
            return f"{_number(p.value)} calendar day{'s' if p.value != 1 else ''}"
        if p.semantics == "rolling_hours":
            return f"{_number(p.value * 24)} hours"
        return f"{_number(p.value)} days"
    if p.unit == "count":
        return _number(p.value)
    return str(p.value)


def render_line(card: Card, condition_id: str) -> Line:
    condition = card.condition(condition_id)
    if condition.template is None:
        return Line(condition_id, (condition.text,))
    segments: list[str | ParamField] = []
    previous: Param | None = None
    for literal, name, _, _ in string.Formatter().parse(condition.template):
        if literal and previous is not None and previous.unit == "days":
            # The displayed value already says "calendar days" or "hours": drop a repeated unit.
            literal = _UNIT_AFTER_DAYS.sub("", literal, count=1)
        if literal:
            segments.append(literal)
        previous = None
        if name is not None:
            p = condition.params[name]
            segments.append(ParamField(f"{condition_id}.{name}", p, format_value(p)))
            previous = p
    return Line(condition_id, tuple(segments))


def render_card(card: Card) -> list[Line]:
    """One line per condition, in card order."""
    return [render_line(card, c.id) for c in card.conditions]


def render_text(card: Card) -> str:
    return "\n".join(f"{i}. {line.text}" for i, line in enumerate(render_card(card), start=1))
