"""Red flag card model: conditions, typed parameters, required fields, variation dimensions."""

from __future__ import annotations

import re
import string
from dataclasses import dataclass, field, replace
from typing import Any

from redflag_sim.world.export import COLUMNS

STATUSES = (
    "draft", "meaning_approved", "behavior_review", "approved",
    "conditions_approved", "detector_approved", "needs_attention",
)
_PROFILE_REF = re.compile(r"\bprofile(?:\.[A-Za-z_][A-Za-z0-9_]*)+")

#: How a realized quantity is compared with a parameter's value ("realized <comparison> value").
#: ``multiple_of``: every realized amount (or count) is a whole multiple of the value, e.g.
#: round-dollar amounts are ``multiple_of: 100`` (or 1000); with ``tolerance`` (a share of
#: the step) "near round" amounts count too (0.05: within $5 of a multiple of $100).
COMPARISONS = (">=", ">", "<=", "<", "==", "!=", "multiple_of")
#: What a parameter's value measures.
UNITS = ("count", "usd", "days", "ratio", "code", "state")
#: How a ``days`` parameter is counted: whole calendar days from the first to the last
#: day (inclusive), or a rolling window of value x 24 hours.
SEMANTICS: dict[str, tuple[str, ...]] = {"days": ("calendar_days", "rolling_hours")}
#: Statistics the world can measure over an example's evidence postings (``world.measure``).
MEASURE_STATS = (
    "count", "span_days", "amount", "distinct_accounts", "distinct_branches",
    "distinct_branch_states", "codes", "debit_credit_ratio", "outflow_delay_days",
)


class CardError(ValueError):
    """A card file is malformed or inconsistent with the export contract."""


@dataclass(frozen=True)
class Param:
    """A condition parameter.

    A *typed* parameter is a threshold: ``value``, ``comparison``, ``unit`` and, for
    ``days``, ``semantics``. The condition holds when the realized quantity compares
    true against ``value``. ``why`` is the short plain-language reason shown to the
    user. ``confirmed`` records that a person settled the semantics (an edge-question
    answer or an explicit edit), so no more edge questions are asked about it.

    An *untyped* parameter has only a ``range`` (and maybe a ``default``), e.g. ``k``
    in "mean + k * sd" against the institution profile.
    """

    value: Any = None
    comparison: str | None = None
    unit: str | None = None
    semantics: str | None = None
    why: str | None = None
    confirmed: bool = False
    #: For ``multiple_of`` only: how far from a multiple still counts as "near round", as a
    #: share of the step (0.05 with a $100 step = within $5). 0 means exactly round.
    tolerance: float | None = None
    range: tuple[float, float] | None = None
    default: float | None = None

    @property
    def typed(self) -> bool:
        return self.value is not None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key in ("value", "comparison", "unit", "semantics", "tolerance", "why"):
            if getattr(self, key) is not None:
                out[key] = getattr(self, key)
        if self.confirmed:
            out["confirmed"] = True
        if self.range is not None:
            out["range"] = list(self.range)
        if self.default is not None:
            out["default"] = self.default
        return out


@dataclass(frozen=True)
class Condition:
    id: str
    text: str
    rule: str | None = None
    params: dict[str, Param] = field(default_factory=dict)
    #: Earlier conditions this one is defined on top of (e.g. it counts only deposits
    #: meeting c1). Breaking any of them may also break this one.
    depends_on: tuple[str, ...] = ()
    #: Plain-language sentence with ``{param}`` placeholders, e.g. "at least {min_count} deposits".
    template: str | None = None

    @property
    def profile_refs(self) -> tuple[str, ...]:
        """Institution-profile parameters this condition refers to (resolved in Plan 003)."""
        return tuple(_PROFILE_REF.findall(self.rule or ""))

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "text": self.text}
        if self.template is not None:
            out["template"] = self.template
        if self.rule is not None:
            out["rule"] = self.rule
        if self.params:
            out["params"] = {k: p.to_dict() for k, p in self.params.items()}
        if self.depends_on:
            out["depends_on"] = list(self.depends_on)
        return out


@dataclass(frozen=True)
class VariationDimension:
    name: str
    range: tuple[float, float] | None = None
    values: tuple[Any, ...] | None = None
    description: str | None = None
    #: Parameters this dimension varies (``"<condition>.<param>"``). Empty: the dimension
    #: varies something no condition constrains, so it must not change the verdict.
    params: tuple[str, ...] = ()
    #: How the world measures the realized value from the evidence postings,
    #: e.g. ``{"stat": "count", "code": "CASH_DEPOSIT"}`` (see ``world.measure``).
    measure: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name}
        if self.range is not None:
            out["range"] = list(self.range)
        if self.values is not None:
            out["values"] = list(self.values)
        if self.params:
            out["param"] = self.params[0] if len(self.params) == 1 else list(self.params)
        if self.measure is not None:
            out["measure"] = dict(self.measure)
        if self.description is not None:
            out["description"] = self.description
        return out


@dataclass(frozen=True)
class Source:
    document: str
    citation: str
    text: str


#: Internal taxonomy tags (``intake.routing.TAGS``), never shown to the user (R40).
_TAG = re.compile(r"^(?:[1-5][A-D]|[678])$")


@dataclass(frozen=True)
class Phase:
    """One timeframe phase of a card, e.g. a baseline before the window (R41)."""

    name: str
    weeks: int


def _card_extras(card_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """The optional routing fields (tags, playbook versions, timeframe); absent on legacy cards."""
    tags = data.get("tags") or []
    playbooks = data.get("playbooks") or {}
    phases = data.get("timeframe") or []
    if not isinstance(tags, list) or not all(isinstance(t, str) and _TAG.match(t) for t in tags):
        raise CardError(f"{card_id}: tags must be a list of taxonomy tags")
    if not isinstance(playbooks, dict) or not all(isinstance(v, str) and v for v in playbooks.values()):
        raise CardError(f"{card_id}: playbooks must map a tag to a version")
    if not isinstance(phases, list):
        raise CardError(f"{card_id}: timeframe must be a list of phases")
    timeframe = []
    for phase in phases:
        weeks = phase.get("weeks") if isinstance(phase, dict) else None
        if not isinstance(weeks, int) or isinstance(weeks, bool) or weeks < 1 or not phase.get("phase"):
            raise CardError(f"{card_id}: each timeframe phase needs a name (phase) and whole weeks >= 1")
        timeframe.append(Phase(str(phase["phase"]), weeks))
    return {"tags": tuple(tags), "playbooks": {str(k): str(v) for k, v in playbooks.items()},
            "timeframe": tuple(timeframe)}


@dataclass(frozen=True)
class Card:
    id: str
    version: int
    status: str
    source: Source
    conditions: tuple[Condition, ...]
    required_fields: tuple[str, ...]
    variation_dimensions: tuple[VariationDimension, ...]
    detector_version: int | None = None
    notes: str | None = None
    #: Routing (optional; legacy cards have none): primary tag first, the playbook version per
    #: tag the card was built with (R55), and the composed timeframe phases (R41).
    tags: tuple[str, ...] = ()
    playbooks: dict[str, str] = field(default_factory=dict)
    timeframe: tuple[Phase, ...] = ()

    def condition(self, condition_id: str) -> Condition:
        for c in self.conditions:
            if c.id == condition_id:
                return c
        raise KeyError(condition_id)

    def param(self, ref: str) -> Param:
        """A parameter by ``"<condition>.<name>"``."""
        cid, _, name = ref.partition(".")
        try:
            return self.condition(cid).params[name]
        except KeyError:
            raise CardError(f"{self.id}: unknown parameter {ref!r}") from None

    def param_refs(self) -> list[str]:
        """Every typed parameter, as ``"<condition>.<name>"``, in card order."""
        return [f"{c.id}.{n}" for c in self.conditions for n, p in c.params.items() if p.typed]

    def dimension(self, name: str) -> VariationDimension:
        for d in self.variation_dimensions:
            if d.name == name:
                return d
        raise KeyError(name)

    def dimensions_for(self, ref: str) -> list[VariationDimension]:
        return [d for d in self.variation_dimensions if ref in d.params]

    def dependents(self, condition_id: str) -> tuple[str, ...]:
        """Conditions that depend on ``condition_id``, directly or transitively, in card order."""
        broken = {condition_id}
        for c in self.conditions:
            if broken.intersection(c.depends_on):
                broken.add(c.id)
        return tuple(c.id for c in self.conditions if c.id in broken and c.id != condition_id)

    def with_status(self, status: str) -> Card:
        _check_status(status)
        return replace(self, status=status)

    # ------------------------------------------------------------- dict I/O
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Card:
        for key in ("id", "version", "status", "source", "conditions", "required_fields",
                    "variation_dimensions"):
            if key not in data:
                raise CardError(f"card is missing required key {key!r}")
        _check_status(data["status"])
        card_id = data["id"]
        for key in ("conditions", "required_fields", "variation_dimensions"):
            if not isinstance(data[key], list):
                raise CardError(f"{card_id}: {key} must be a list")
        conditions = tuple(_condition(card_id, c) for c in data["conditions"])
        if not conditions:
            raise CardError(f"{card_id}: a card needs at least one condition")
        seen: set[str] = set()
        for c in conditions:
            if c.id in seen:
                raise CardError(f"{card_id}: duplicate condition id {c.id!r}")
            for dep in c.depends_on:
                if dep not in seen:
                    raise CardError(
                        f"{card_id}: condition {c.id!r} depends_on {dep!r}, which is not an "
                        "earlier condition"
                    )
            seen.add(c.id)
        required = tuple(data["required_fields"])
        for ref in required:
            table, _, column = ref.partition(".")
            if column not in COLUMNS.get(table, ()):
                raise CardError(f"{card_id}: required field {ref!r} is not an exported column")
        source = data["source"]
        if not isinstance(source, dict) or not {"document", "citation", "text"} <= source.keys():
            raise CardError(f"{card_id}: source needs document, citation and text")
        if not isinstance(data["version"], int) or isinstance(data["version"], bool):
            raise CardError(f"{card_id}: version must be an integer, got {data['version']!r}")
        dimensions = tuple(_dimension(card_id, d) for d in data["variation_dimensions"])
        names = [d.name for d in dimensions]
        if len(names) != len(set(names)):
            raise CardError(f"{card_id}: duplicate variation dimension names {names}")
        by_id = {c.id: c for c in conditions}
        for d in dimensions:
            for ref in d.params:
                cid, _, pname = ref.partition(".")
                param = by_id[cid].params.get(pname) if cid in by_id else None
                if param is None or not param.typed:
                    raise CardError(
                        f"{card_id}: variation dimension {d.name!r} is linked to unknown "
                        f"parameter {ref!r}"
                    )
        return cls(
            id=card_id,
            version=data["version"],
            status=data["status"],
            source=Source(source["document"], source["citation"], source["text"]),
            conditions=conditions,
            required_fields=required,
            variation_dimensions=dimensions,
            detector_version=data.get("detector_version"),
            notes=data.get("notes"),
            **_card_extras(card_id, data),
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "version": self.version,
            "status": self.status,
        }
        if self.detector_version is not None:
            out["detector_version"] = self.detector_version
        out["source"] = {
            "document": self.source.document,
            "citation": self.source.citation,
            "text": self.source.text,
        }
        out["conditions"] = [c.to_dict() for c in self.conditions]
        out["required_fields"] = list(self.required_fields)
        out["variation_dimensions"] = [d.to_dict() for d in self.variation_dimensions]
        if self.notes is not None:
            out["notes"] = self.notes
        if self.tags:
            out["tags"] = list(self.tags)
        if self.playbooks:
            out["playbooks"] = dict(self.playbooks)
        if self.timeframe:
            out["timeframe"] = [{"phase": p.name, "weeks": p.weeks} for p in self.timeframe]
        return out


def set_param(
    card: Card, ref: str, value: Any = None, *, semantics: str | None = None, comparison: str | None = None,
    tolerance: float | None = None,
) -> Card:
    """A copy of ``card`` with one parameter edited and ``version`` bumped.

    Setting ``semantics`` also marks it confirmed (a person chose it). ``comparison`` changes
    the kind of rule (e.g. "==" to "multiple_of" when the AI mis-drafted a round-amount rule).
    Returns ``card`` itself when nothing changes.
    """
    old = card.param(ref)
    if not old.typed:
        raise CardError(f"{card.id}: parameter {ref!r} is not a typed threshold")
    new = old
    if value is not None and value != old.value:
        new = replace(new, value=value)
    if comparison is not None and comparison != old.comparison:
        new = replace(new, comparison=comparison)
        if comparison != "multiple_of":
            new = replace(new, tolerance=None)
    if tolerance is not None and tolerance != (old.tolerance or 0):
        new = replace(new, tolerance=tolerance)
    if semantics is not None and (semantics != old.semantics or not old.confirmed):
        new = replace(new, semantics=semantics, confirmed=True)
    if new == old:
        return card
    _check_param(f"{card.id}.{ref}", new)
    cid, _, name = ref.partition(".")
    conditions = tuple(
        replace(c, params={**c.params, name: new}) if c.id == cid else c for c in card.conditions
    )
    return replace(card, conditions=conditions, version=card.version + 1)


def rule_warnings(card: Card) -> list[tuple[str, str]]:
    """Rules that are probably mis-drafted, as ``(param ref, plain-language warning)``.

    An unlinked "exactly $X" (or "anything but $X") amount rule on a card that varies
    amounts would hold for no amount the sweep tries, or would be skipped by the expected
    verdict; it almost always means "a multiple of $X" (round amounts).
    """
    varies_amounts = any((d.measure or {}).get("stat") == "amount" for d in card.variation_dimensions)
    linked = {ref for d in card.variation_dimensions for ref in d.params}
    out = []
    for ref in card.param_refs():
        p = card.param(ref)
        if p.unit == "usd" and p.comparison in ("==", "!=") and ref not in linked and varies_amounts:
            word = "equals" if p.comparison == "==" else "differs from"
            out.append((ref, (
                f"This rule says every amount {word} ${p.value:,g}. If it means round amounts (whole multiples "
                f"of ${p.value:,g}), choose the rule \"a multiple of\"."
            )))
    return out


def _check_status(status: str) -> None:
    if status not in STATUSES:
        raise CardError(f"unknown status {status!r}; expected one of {STATUSES}")


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _range(owner: str, raw: Any) -> tuple[float, float]:
    numeric = isinstance(raw, list | tuple) and len(raw) == 2 and all(_is_number(v) for v in raw)
    if not numeric or raw[0] > raw[1]:
        raise CardError(f"{owner}: range must be [low, high], got {raw!r}")
    return (raw[0], raw[1])


def _placeholders(owner: str, template: str) -> list[str]:
    try:
        return [f for _, f, _, _ in string.Formatter().parse(template) if f is not None]
    except ValueError as exc:
        raise CardError(f"{owner}: malformed template {template!r}: {exc}") from None


def _check_param(owner: str, p: Param) -> None:
    if p.comparison not in COMPARISONS:
        raise CardError(f"{owner}: unknown comparison {p.comparison!r}; expected one of {COMPARISONS}")
    if p.unit not in UNITS:
        raise CardError(f"{owner}: unknown unit {p.unit!r}; expected one of {UNITS}")
    allowed = SEMANTICS.get(p.unit, ())
    if p.semantics is not None and p.semantics not in allowed:
        raise CardError(
            f"{owner}: unknown semantics {p.semantics!r} for unit {p.unit!r}; expected one of {allowed}"
        )
    if p.unit in ("code", "state"):
        if not isinstance(p.value, str):
            raise CardError(f"{owner}: a {p.unit} parameter's value must be a string")
    elif not _is_number(p.value):
        raise CardError(f"{owner}: value must be a number, got {p.value!r}")
    if p.comparison == "multiple_of" and (p.unit not in ("usd", "count") or p.value <= 0):
        raise CardError(f"{owner}: multiple_of needs a positive usd or count value, got {p.value!r} {p.unit}")
    if p.tolerance is not None:
        if p.comparison != "multiple_of":
            raise CardError(f"{owner}: tolerance applies only to multiple_of (near-round) rules")
        if not _is_number(p.tolerance) or not 0 <= p.tolerance < 0.5:
            raise CardError(
                f"{owner}: tolerance must be a share of the step from 0 up to (not including) 0.5, "
                f"e.g. 0.05 for 5%; got {p.tolerance!r}"
            )


def _param(owner: str, raw: dict[str, Any]) -> Param:
    if raw.get("value") is None:
        if raw.get("range") is None:
            raise CardError(f"{owner}: a parameter needs a value (typed) or a range")
        return Param(range=_range(owner, raw["range"]), default=raw.get("default"))
    param = Param(
        value=raw["value"],
        comparison=raw.get("comparison"),
        unit=raw.get("unit"),
        semantics=raw.get("semantics"),
        why=raw.get("why"),
        confirmed=bool(raw.get("confirmed", False)),
        tolerance=raw.get("tolerance"),
        range=_range(owner, raw["range"]) if raw.get("range") is not None else None,
        default=raw.get("default"),
    )
    _check_param(owner, param)
    return param


def _condition(card_id: str, raw: dict[str, Any]) -> Condition:
    if not isinstance(raw, dict) or "id" not in raw or "text" not in raw:
        raise CardError(f"{card_id}: every condition needs id and text, got {raw!r}")
    owner = f"{card_id}.{raw['id']}"
    params = {}
    for name, p in (raw.get("params") or {}).items():
        if not isinstance(p, dict):
            raise CardError(f"{owner}: param {name!r} must be a mapping")
        params[name] = _param(f"{owner}.{name}", p)
    template = raw.get("template")
    if template is not None:
        for placeholder in _placeholders(owner, template):
            if placeholder not in params or not params[placeholder].typed:
                raise CardError(f"{owner}: template refers to unknown parameter {placeholder!r}")
    return Condition(
        id=str(raw["id"]),
        text=raw["text"],
        rule=raw.get("rule"),
        params=params,
        depends_on=tuple(str(d) for d in raw.get("depends_on") or ()),
        template=template,
    )


def _dimension(card_id: str, raw: dict[str, Any]) -> VariationDimension:
    if not isinstance(raw, dict):
        raise CardError(f"{card_id}: variation dimension must be a mapping, got {raw!r}")
    name = raw.get("name")
    if not name:
        raise CardError(f"{card_id}: variation dimension needs a name, got {raw!r}")
    if raw.get("range") is None and raw.get("values") is None:
        raise CardError(f"{card_id}: variation dimension {name!r} needs a range or values")
    linked = raw.get("param")
    if linked is None:
        params: tuple[str, ...] = ()
    elif isinstance(linked, str):
        params = (linked,)
    elif isinstance(linked, list) and all(isinstance(r, str) for r in linked):
        params = tuple(linked)
    else:
        raise CardError(f"{card_id}: variation dimension {name!r}: param must be a string or list")
    measure = raw.get("measure")
    if measure is not None and (not isinstance(measure, dict) or measure.get("stat") not in MEASURE_STATS):
        stat = measure.get("stat") if isinstance(measure, dict) else measure
        raise CardError(
            f"{card_id}: variation dimension {name!r} has unknown measure stat {stat!r}; "
            f"expected one of {MEASURE_STATS}"
        )
    return VariationDimension(
        name=name,
        range=_range(f"{card_id}.{name}", raw["range"]) if raw.get("range") is not None else None,
        values=tuple(raw["values"]) if raw.get("values") is not None else None,
        description=raw.get("description"),
        params=params,
        measure=dict(measure) if measure is not None else None,
    )
