"""Red flag card model: conditions, required fields, variation dimensions, status."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

from redflag_sim.world.export import COLUMNS

STATUSES = ("draft", "conditions_approved", "detector_approved", "needs_attention")
_PROFILE_REF = re.compile(r"\bprofile(?:\.[A-Za-z_][A-Za-z0-9_]*)+")


class CardError(ValueError):
    """A card file is malformed or inconsistent with the export contract."""


@dataclass(frozen=True)
class Param:
    """A tunable condition parameter, e.g. ``k`` in "mean + k * sd"."""

    range: tuple[float, float]
    default: float | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"range": list(self.range)}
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

    @property
    def profile_refs(self) -> tuple[str, ...]:
        """Institution-profile parameters this condition refers to (resolved in Plan 003)."""
        return tuple(_PROFILE_REF.findall(self.rule or ""))

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "text": self.text}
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

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name}
        if self.range is not None:
            out["range"] = list(self.range)
        if self.values is not None:
            out["values"] = list(self.values)
        if self.description is not None:
            out["description"] = self.description
        return out


@dataclass(frozen=True)
class Source:
    document: str
    citation: str
    text: str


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

    def condition(self, condition_id: str) -> Condition:
        for c in self.conditions:
            if c.id == condition_id:
                return c
        raise KeyError(condition_id)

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
        return cls(
            id=card_id,
            version=data["version"],
            status=data["status"],
            source=Source(source["document"], source["citation"], source["text"]),
            conditions=conditions,
            required_fields=required,
            variation_dimensions=tuple(_dimension(card_id, d) for d in data["variation_dimensions"]),
            detector_version=data.get("detector_version"),
            notes=data.get("notes"),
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
        return out


def _check_status(status: str) -> None:
    if status not in STATUSES:
        raise CardError(f"unknown status {status!r}; expected one of {STATUSES}")


def _range(owner: str, raw: Any) -> tuple[float, float]:
    numeric = isinstance(raw, list | tuple) and len(raw) == 2 and all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in raw
    )
    if not numeric or raw[0] > raw[1]:
        raise CardError(f"{owner}: range must be [low, high], got {raw!r}")
    return (raw[0], raw[1])


def _condition(card_id: str, raw: dict[str, Any]) -> Condition:
    if not isinstance(raw, dict) or "id" not in raw or "text" not in raw:
        raise CardError(f"{card_id}: every condition needs id and text, got {raw!r}")
    owner = f"{card_id}.{raw['id']}"
    params = {}
    for name, p in (raw.get("params") or {}).items():
        if not isinstance(p, dict):
            raise CardError(f"{owner}: param {name!r} must be a mapping with a range")
        params[name] = Param(range=_range(f"{owner}.{name}", p.get("range")), default=p.get("default"))
    return Condition(
        id=str(raw["id"]),
        text=raw["text"],
        rule=raw.get("rule"),
        params=params,
        depends_on=tuple(str(d) for d in raw.get("depends_on") or ()),
    )


def _dimension(card_id: str, raw: dict[str, Any]) -> VariationDimension:
    if not isinstance(raw, dict):
        raise CardError(f"{card_id}: variation dimension must be a mapping, got {raw!r}")
    name = raw.get("name")
    if not name:
        raise CardError(f"{card_id}: variation dimension needs a name, got {raw!r}")
    if raw.get("range") is None and raw.get("values") is None:
        raise CardError(f"{card_id}: variation dimension {name!r} needs a range or values")
    return VariationDimension(
        name=name,
        range=_range(f"{card_id}.{name}", raw["range"]) if raw.get("range") is not None else None,
        values=tuple(raw["values"]) if raw.get("values") is not None else None,
        description=raw.get("description"),
    )
