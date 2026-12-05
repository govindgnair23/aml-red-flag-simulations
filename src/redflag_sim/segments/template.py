"""Segment templates: data that says what an ordinary customer segment looks like.

A template is validated by code (``validate_template``); it never carries free text that
can reach an observable column. ``industries`` must come from the fixed vocabulary, and
every setting key from ``vocabulary.SETTINGS``.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from redflag_sim.segments.vocabulary import (
    ATM_MEAN,
    BUSINESS,
    CARD_PURCHASE_FLOOR,
    COST_CAP,
    COUNTRIES,
    INDIVIDUAL,
    INDUSTRIES,
    OCCUPATIONS,
    PAYROLL_PER_EMPLOYEE,
    RECEIPT_SHARE_KEYS,
    SETTINGS,
    SHARE_KEYS,
    SUPPLIER_SPEND,
    WIRE_AMOUNT,
    WIRE_OUT_SHARE,
    Range,
)
from redflag_sim.world.codes import CODES
from redflag_sim.world.institution import PLAIN_NAMES, Profile

__all__ = ["Range", "SegmentTemplate", "TemplateError", "validate_template"]

_CUSTOMER_TYPES = (INDIVIDUAL, BUSINESS)
_WEEKS_PER_MONTH = 52 / 12
_COUNT_KEYS = frozenset({"employees", "regular_suppliers", "atm_withdrawals_per_month",
                         "card_purchases_per_month", "foreign_wires_per_year"})
_KIND_NAMES = {**{c: n.lower() for c, n in PLAIN_NAMES.items()}, "FOREIGN": "foreign"}


class TemplateError(ValueError):
    """A template that is malformed: unknown keys or kinds, or words outside the vocabulary."""


@dataclass(frozen=True)
class SegmentTemplate:
    segment_id: str
    version: int
    name: str
    description: str
    customer_type: str
    industries: tuple[str, ...]
    settings: Mapping[str, Range | tuple[str, ...]]
    planned_kinds: frozenset[str]

    def __post_init__(self) -> None:
        if self.customer_type not in _CUSTOMER_TYPES:
            raise TemplateError(f"customer_type must be {' or '.join(_CUSTOMER_TYPES)}, got {self.customer_type!r}")
        allowed = INDUSTRIES if self.customer_type == BUSINESS else OCCUPATIONS
        bad = [i for i in self.industries if i not in allowed]
        if bad:
            raise TemplateError(
                f"not a known {'industry' if self.customer_type == BUSINESS else 'occupation'} "
                f"for {self.customer_type} segments: {', '.join(map(repr, bad))}"
            )
        for key, value in self.settings.items():
            setting = SETTINGS.get(key)
            if setting is None:
                raise TemplateError(f"unknown setting: {key}")
            if self.customer_type not in setting.customer_types:
                raise TemplateError(f"setting {key} does not apply to {self.customer_type} segments")
            if setting.kind == "range" and not isinstance(value, Range):
                raise TemplateError(f"setting {key} needs a range (low and high)")
            if setting.kind != "range" and (isinstance(value, Range) or not all(isinstance(v, str) for v in value)):
                raise TemplateError(f"setting {key} needs a list of values")
        unknown = sorted(k for k in self.planned_kinds if k not in CODES and k != "FOREIGN")
        if unknown:
            raise TemplateError(f"unknown activity kind(s): {', '.join(unknown)}")
        object.__setattr__(self, "industries", tuple(self.industries))
        object.__setattr__(self, "planned_kinds", frozenset(self.planned_kinds))
        frozen = {k: v if isinstance(v, Range) else tuple(v) for k, v in self.settings.items()}
        object.__setattr__(self, "settings", MappingProxyType(frozen))

    def __hash__(self) -> int:
        return hash((self.segment_id, self.version, self.sha256()))

    # ------------------------------------------------------------ serialisation
    @classmethod
    def from_dict(cls, data: Any) -> SegmentTemplate:
        if not isinstance(data, Mapping):
            raise TemplateError("a segment template must be a mapping")
        try:
            settings = {k: _read_value(k, v) for k, v in (data["settings"] or {}).items()}
            return cls(
                segment_id=str(data["segment_id"]), version=int(data["version"]), name=str(data["name"]),
                description=str(data["description"]), customer_type=str(data["customer_type"]),
                industries=tuple(data["industries"]), settings=settings,
                planned_kinds=frozenset(data.get("planned_kinds") or ()),
            )
        except KeyError as exc:
            raise TemplateError(f"a segment template needs {exc.args[0]}") from None
        except (TypeError, ValueError) as exc:
            if isinstance(exc, TemplateError):
                raise
            raise TemplateError(f"malformed segment template: {exc}") from None

    def to_dict(self) -> dict[str, Any]:
        return {
            "segment_id": self.segment_id, "version": self.version, "name": self.name,
            "description": self.description, "customer_type": self.customer_type,
            "industries": list(self.industries),
            "settings": {k: _write_value(v) for k, v in self.settings.items()},
            "planned_kinds": sorted(self.planned_kinds),
        }

    def sha256(self) -> str:
        """Hash of the content (not the version), so an unchanged template hashes the same."""
        content = {k: v for k, v in self.to_dict().items() if k != "version"}
        return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()

    # ------------------------------------------------------------ queries
    def kinds(self) -> frozenset[str]:
        """Activity kinds the settings generate at a non-zero rate."""
        out: set[str] = set()
        for key, value in self.settings.items():
            if isinstance(value, Range) and value.high > 0:
                out |= SETTINGS[key].kinds
        return frozenset(out)


def _read_value(key: str, raw: Any) -> Range | tuple[str, ...]:
    if isinstance(raw, Mapping):
        low, high = raw.get("low"), raw.get("high")
        if any(isinstance(v, bool) or not isinstance(v, int | float) for v in (low, high)):
            raise TemplateError(f"setting {key} needs numbers for low and high")
        if not (math.isfinite(low) and math.isfinite(high)):  # type: ignore[arg-type]
            raise TemplateError(f"setting {key} needs finite numbers for low and high")
        return Range(float(low), float(high))  # type: ignore[arg-type]
    if isinstance(raw, list | tuple):
        return tuple(raw)
    raise TemplateError(f"setting {key} must be a range or a list of values")


def _write_value(value: Range | tuple[str, ...]) -> Any:
    return {"low": value.low, "high": value.high} if isinstance(value, Range) else list(value)


# ------------------------------------------------------------------ validation
def validate_template(t: SegmentTemplate, institution: Profile) -> list[str]:
    """Plain-language problems with a template at this institution; empty means valid."""
    found: list[str] = []
    label = {k: SETTINGS[k].label for k in SETTINGS}
    for key, value in t.settings.items():
        if isinstance(value, Range):
            found += _range_problems(key, value, label[key])
        elif SETTINGS[key].kind == "choice":
            bad = [v for v in value if v not in SETTINGS[key].choices]
            if bad or not value:
                found.append(f"{label[key]}: pick from {', '.join(c.replace('_', ' ') for c in SETTINGS[key].choices)}"
                             + (f" ({', '.join(map(str, bad))} is not one of them)" if bad else ""))
        else:
            bad = [v for v in value if v not in COUNTRIES]
            if bad:
                found.append(f"{label[key]}: {', '.join(bad)} is not a country code we know "
                             "(use two-letter codes such as MX)")
    found += _receipt_share_problems(t)
    found += _cost_problems(t)
    found += _foreign_problems(t)
    found += _offered_problems(t, institution)
    found += _cash_limit_problems(t, institution)
    found += _planned_problems(t)
    return found


def _range_problems(key: str, r: Range, name: str) -> list[str]:
    if not (math.isfinite(r.low) and math.isfinite(r.high)):
        return [f"{name} must be a plain number, not infinite or not-a-number"]
    if r.low > r.high:
        return [f"{name}: the low value ({_num(r.low)}) is above the high value ({_num(r.high)})"]
    if r.low < 0:
        return [f"{name} cannot be negative"]
    if key in SHARE_KEYS and r.high > 1:
        return [f"{name} cannot be more than 100%"]
    return []


def _receipt_share_problems(t: SegmentTemplate) -> list[str]:
    """A business's receipt shares must be able to add up to exactly 100% inside their ranges."""
    if t.customer_type != BUSINESS:
        return []
    ranges = {k: t.settings.get(k) for k in RECEIPT_SHARE_KEYS}
    if any(isinstance(r, Range) and not _sound(r) for r in ranges.values()):
        return []  # already reported as a problem of its own
    given = {k: r for k, r in ranges.items() if isinstance(r, Range)}
    names = ", ".join(SETTINGS[k].label for k in (given or RECEIPT_SHARE_KEYS))
    if sum(r.low for r in given.values()) > 1.0 + 1e-9:
        return [f"{names}: the lowest values add up to more than 100% of receipts"]
    if sum(r.high for r in given.values()) < 1.0 - 1e-9:
        return [(f"{names}: the highest values add up to less than 100% of receipts, so some receipts "
                 "would arrive by no channel; raise a share's high value")]
    return []


def _lowest_costs(t: SegmentTemplate) -> tuple[float, float, str] | None:
    """(lowest monthly costs, lowest revenue or income, what they are) or None when not computable."""
    def low(key: str) -> float:
        r = t.settings.get(key)
        return math.ceil(r.low) if isinstance(r, Range) and key in _COUNT_KEYS else (
            r.low if isinstance(r, Range) else 0.0)

    def high(key: str) -> float:
        r = t.settings.get(key)
        return r.high if isinstance(r, Range) else 0.0

    volume_key = "monthly_revenue" if t.customer_type == BUSINESS else "monthly_income"
    volume = t.settings.get(volume_key)
    keys = ("rent", "employees", "regular_suppliers") if t.customer_type == BUSINESS else (
        "housing_payment", "atm_withdrawals_per_month", "card_purchases_per_month", "foreign_wires_per_year")
    if not isinstance(volume, Range) or any(
            isinstance(r, Range) and not _sound(r) for r in (volume, *(t.settings.get(k) for k in keys))):
        return None  # already reported as a problem of its own
    if t.customer_type == BUSINESS:
        suppliers = SUPPLIER_SPEND.low * volume.low if high("regular_suppliers") > 0 else 0.0
        costs = low("rent") + low("employees") * PAYROLL_PER_EMPLOYEE.low + suppliers
        what = (f"rent, payroll{' and supplier payments' if suppliers else ''} come to at least ${costs:,.0f} "
                f"a month ({SETTINGS['rent'].label} and {SETTINGS['employees'].label})")
    else:
        wires = low("foreign_wires_per_year") / 12 * WIRE_OUT_SHARE * WIRE_AMOUNT.low * volume.low
        costs = (low("housing_payment") + low("atm_withdrawals_per_month") * ATM_MEAN
                 + low("card_purchases_per_month") * CARD_PURCHASE_FLOOR + wires)
        what = (f"housing, card purchases and cash withdrawals come to at least ${costs:,.0f} a month "
                f"({SETTINGS['housing_payment'].label})")
    return costs, volume.low, what


def _cost_problems(t: SegmentTemplate) -> list[str]:
    """The lowest costs must fit under COST_CAP of the lowest revenue (or income), so every
    customer drawn from the template can pay its way with every fact inside its range."""
    lowest = _lowest_costs(t)
    if lowest is None:
        return []
    costs, volume, what = lowest
    if costs > COST_CAP * volume + 1e-6:
        label = SETTINGS["monthly_revenue" if t.customer_type == BUSINESS else "monthly_income"].label.lower()
        return [(
            f"Costs can exceed revenue: {what}, more than {COST_CAP:.0%} of the lowest {label} "
            f"(${volume:,.0f}); lower those costs or raise the {label}"
        )]
    return []


def _foreign_problems(t: SegmentTemplate) -> list[str]:
    out = []
    active = "foreign_supplier_share" if t.customer_type == BUSINESS else "foreign_wires_per_year"
    rate = t.settings.get(active)
    if not (isinstance(rate, Range) and rate.high > 0):
        return []
    if t.customer_type == BUSINESS:
        suppliers = t.settings.get("regular_suppliers")
        if not (isinstance(suppliers, Range) and suppliers.low >= 1):
            out.append(f"{SETTINGS[active].label}: foreign supplier payments need at least one regular supplier "
                       f"(set the low value of {SETTINGS['regular_suppliers'].label.lower()} to 1 or more)")
    if not t.settings.get("foreign_countries"):
        out.append(f"{SETTINGS[active].label} is above zero: name at least one country in "
                   f"{SETTINGS['foreign_countries'].label.lower()}")
    return out


def _offered_problems(t: SegmentTemplate, institution: Profile) -> list[str]:
    out = []
    for key, value in t.settings.items():
        if not (isinstance(value, Range) and value.high > 0):
            continue
        for code in sorted(SETTINGS[key].kinds):
            if code != "FOREIGN" and code not in institution.offered:
                out.append(f"{SETTINGS[key].label} is above zero, but this institution does not offer "
                           f"{_KIND_NAMES[code]} ({PLAIN_NAMES[code]})")
    return out


def _cash_limit_problems(t: SegmentTemplate, institution: Profile) -> list[str]:
    """Cash arriving in a month must fit what the teller deposit limit lets one account take."""
    if "CASH_DEPOSIT" not in institution.offered:
        return []
    daily = institution.limit("CASH_DEPOSIT", t.customer_type).daily
    if daily is None:
        return []
    share_key, volume_key = (("cash_share_of_receipts", "monthly_revenue") if t.customer_type == BUSINESS
                             else ("cash_income_share", "monthly_income"))
    share, volume = t.settings.get(share_key), t.settings.get(volume_key)
    if not (isinstance(share, Range) and isinstance(volume, Range)):
        return []
    capacity = float(daily) * len(institution.teller_days) * _WEEKS_PER_MONTH
    cash = share.low * volume.low
    if cash > capacity:
        return [(
            f"{SETTINGS[share_key].label}: at least ${cash:,.0f} a month in cash is more than the "
            f"deposit limit lets one account take (about ${capacity:,.0f} a month); lower the share "
            f"or the {SETTINGS[volume_key].label.lower()}"
        )]
    return []


def _planned_problems(t: SegmentTemplate) -> list[str]:
    generated = t.kinds()
    return [f"Planned {_KIND_NAMES[k]} activity never happens in this segment: no setting is above zero "
            "for it" for k in sorted(t.planned_kinds - generated)]


def _sound(r: Range) -> bool:
    return math.isfinite(r.low) and math.isfinite(r.high) and 0 <= r.low <= r.high


def _num(x: float) -> str:
    return str(int(x)) if x == int(x) else f"{x:g}"
