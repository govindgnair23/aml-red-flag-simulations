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


def _plural(n: float, word: str) -> str:
    return f"{_amount(n)} {word}{'' if n == 1 else 's'}"


def _amount(n: float) -> str:
    n = round(n, 2)
    return f"{int(n):,}" if float(n).is_integer() else f"{n:,.2f}".rstrip("0").rstrip(".")


def format_duration(hours: float) -> str:
    """A duration as a person reads it (R66): days from 24 hours up, hours only below a day.

    168 → "7 days", 135 → "5 days and 15 hours", 18 → "18 hours", 24 → "1 day".
    Every page, sentence, scenario, edge question and check message uses this.
    """
    hours = round(float(hours), 2)
    if abs(hours) < 24:
        return _plural(hours, "hour")
    days, rest = divmod(hours, 24)
    rest = round(rest, 2)
    if rest == 0:
        return _plural(days, "day")
    return f"{_plural(days, 'day')} and {_plural(rest, 'hour')}"


def format_days(days: float) -> str:
    """A number of days (fractions allowed) through the same rule, e.g. 1.5 → "1 day and 12 hours"."""
    return format_duration(float(days) * 24)


#: How days are counted, in plain words (R66). Shown wherever the choice is made or explained.
SEMANTICS_WORDS = {
    "calendar_days": "counted by calendar date (Monday to Sunday is 7 days)",
    "rolling_hours": "counted from the exact time (Monday 5 pm to the next Monday 5 pm)",
}


def format_margin(p: Param) -> str:
    """An approximate threshold's margin in plain words, e.g. "give or take 5 points"."""
    m = p.margin or 0
    if p.unit == "ratio":
        return f"give or take {_amount(m * 100)} points"
    if p.unit == "usd":
        return f"give or take ${_number(m)}"
    if p.unit == "days":
        return f"give or take {format_days(m)}"
    return f"give or take {_amount(m)}"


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
            return f"{_number(p.value)} calendar day{'s' if p.value != 1 else ''}"  # whole days by definition
        if p.semantics == "rolling_hours":
            return f"{format_days(p.value)} (counted from the exact time)"
        return format_days(p.value)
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
            shown = format_value(p)
            if p.effective_margin:
                shown = f"about {shown} ({format_margin(p)})"
            segments.append(ParamField(f"{condition_id}.{name}", p, shown))
            previous = p
    return Line(condition_id, tuple(segments))


def render_card(card: Card) -> list[Line]:
    """One line per condition, in card order."""
    return [render_line(card, c.id) for c in card.conditions]


def render_text(card: Card) -> str:
    return "\n".join(f"{i}. {line.text}" for i, line in enumerate(render_card(card), start=1))
