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

from redflag_sim.segments.activity import CHECK_MEDIAN
from redflag_sim.segments.truth import CARD_SPEND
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
from redflag_sim.world.codes import BRANCH_CHANNELS, CODES
from redflag_sim.world.institution import PLAIN_NAMES, Profile
from redflag_sim.world.rules import (
    CAP_HEADROOM,
    MONTHLY_VARIATION,
    SEASON_FACTORS,
    AtmWithdrawal,
)

__all__ = ["HOME_COUNTRY", "Range", "SegmentTemplate", "TemplateError", "validate_template"]

#: The bank's own country: a counterparty here is not foreign.
HOME_COUNTRY = "US"

_CUSTOMER_TYPES = (INDIVIDUAL, BUSINESS)
_COUNT_KEYS = frozenset({"employees", "regular_suppliers", "atm_withdrawals_per_month",
                         "card_purchases_per_month", "check_deposits_per_month", "foreign_wires_per_year"})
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
    def _active(self, key: str) -> bool:
        """Whether the setting can draw above zero: a count needs a whole number of at least 1."""
        value = self.settings.get(key)
        if not isinstance(value, Range) or not value.high > 0:
            return False
        return key not in _COUNT_KEYS or math.floor(value.high + 1e-9) >= 1

    def _abroad(self) -> bool:
        """Whether the template names a counterparty country other than the bank's own (US)."""
        return any(c != HOME_COUNTRY for c in self.settings.get("foreign_countries") or ())

    def kinds(self) -> frozenset[str]:
        """Activity kinds the settings can generate: those of a setting that can draw above zero
        (``FOREIGN`` only with a country abroad)."""
        out: set[str] = set()
        for key in self.settings:
            if self._active(key):
                out |= SETTINGS[key].kinds
        if not self._abroad():
            out.discard("FOREIGN")
        return frozenset(out)

    def foreign_codes(self) -> frozenset[str]:
        """Transaction codes the template generates with a counterparty abroad (with their direction):
        an individual's foreign wires go both ways, a business's foreign supplier payments go out."""
        if not self._abroad():
            return frozenset()
        out: set[str] = set()
        for key in self.settings:
            if "FOREIGN" in SETTINGS[key].kinds and self._active(key):
                out |= SETTINGS[key].kinds - {"FOREIGN"}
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
    if not t.industries:
        word = "industry" if t.customer_type == BUSINESS else "occupation"
        found.append(f"name at least one {word} for this segment's customers")
    volume = "monthly_revenue" if t.customer_type == BUSINESS else "monthly_income"
    given = t.settings.get(volume)
    if not isinstance(given, Range):
        found.append(f"{label[volume]}: this segment needs it (every customer's activity and costs scale from it)")
    elif _sound(given) and not given.high > 0:
        found.append(f"{label[volume]} must be above zero (every customer's activity and costs scale from it)")
    for key, value in t.settings.items():
        if isinstance(value, Range):
            found += _range_problems(key, value, label[key]) or _count_problems(key, value, label[key])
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
            if HOME_COUNTRY in value:
                found.append(f"{label[key]}: {HOME_COUNTRY} is this bank's own country, so payments there are not "
                             f"foreign; remove {HOME_COUNTRY} and name countries abroad (such as MX)")
    found += _receipt_share_problems(t)
    found += _cost_problems(t)
    found += _foreign_problems(t)
    found += _offered_problems(t, institution)
    found += _limit_problems(t, institution)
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


#: Days a month always has for postings: Feb has four of each weekday, and 20 weekdays.
_MIN_WEEKDAYS = 20
#: The most a staff payroll run varies around half the monthly payroll (``StaffPayroll``).
_PAYROLL_RUN_HIGH = 1.05
#: The most a regular supplier's stable weight can exceed the average (weights 0.5 to 1.5).
_SUPPLIER_WEIGHT = (0.5, 1.5)
#: The most a foreign wire varies around its typical amount (``ForeignWires``).
_WIRE_SIZE_HIGH = 1.2
#: A posting whose amount varies freely (log-normal) is checked at twice its mean, so the
#: larger ones still fit under a cap.
_LARGE_POSTING = 2.0
#: ATM amounts (``AtmWithdrawal``) and a personal check's mean (log-normal, sigma 0.6).
_ATM_AMOUNTS: tuple[float, ...] = tuple(float(a) for a in AtmWithdrawal().amount.options)  # type: ignore[attr-defined]
_CHECK_MEAN = CHECK_MEDIAN * math.exp(0.6**2 / 2)


@dataclass(frozen=True)
class _Postings:
    """One rule's postings of ``code`` at the template's high end, for the limit check.

    ``monthly`` is set for receipts the rule splits over distinct days to stay under the caps
    (``world.rules.Receipts``); ``largest`` for rules that post a set amount per posting.
    """

    key: str
    code: str
    monthly: float = 0.0
    largest: float = 0.0


def _high_end_postings(t: SegmentTemplate) -> list[_Postings]:
    """What each setting posts at its highest values, rule by rule (``segments.activity``)."""
    def hi(key: str) -> float:
        r = t.settings.get(key)
        return r.high if isinstance(r, Range) and _sound(r) else 0.0

    def lo(key: str) -> float:
        r = t.settings.get(key)
        return r.low if isinstance(r, Range) and _sound(r) else 0.0

    variation = float(MONTHLY_VARIATION.high or 1.0)
    out: list[_Postings] = []
    if t.customer_type == BUSINESS:
        revenue = hi("monthly_revenue")
        seasons = t.settings.get("seasonality") or ("none",)
        peak = max(max(SEASON_FACTORS.get(s, {}).values(), default=1.0) for s in seasons)
        for key, code in zip(RECEIPT_SHARE_KEYS, ("CASH_DEPOSIT", "ACH_CREDIT", "CHECK_DEPOSIT"), strict=True):
            out.append(_Postings(key, code, monthly=hi(key) * revenue * peak * variation))
        payroll = min(hi("employees") * PAYROLL_PER_EMPLOYEE.high, COST_CAP * revenue)
        out.append(_Postings("employees", "ACH_DEBIT", largest=payroll / 2 * _PAYROLL_RUN_HIGH))
        if hi("regular_suppliers") > 0:
            spend = SUPPLIER_SPEND.high * revenue
            k = max(1, math.ceil(lo("regular_suppliers") - 1e-9))
            low_w, high_w = _SUPPLIER_WEIGHT
            share = high_w / (high_w + low_w * (k - 1))
            out.append(_Postings("regular_suppliers", "ACH_DEBIT",
                                 largest=spend * (1 - lo("foreign_supplier_share")) * share * variation))
            out.append(_Postings("foreign_supplier_share", "WIRE_OUT",
                                 largest=spend * hi("foreign_supplier_share") * variation))
        out.append(_Postings("rent", "BILL_PAY", largest=hi("rent")))
        return out
    income = hi("monthly_income")
    out.append(_Postings("monthly_income", "PAYROLL", largest=income * (1 - lo("cash_income_share")) / 2))
    out.append(_Postings("cash_income_share", "CASH_DEPOSIT", monthly=income * hi("cash_income_share") * variation))
    if hi("card_purchases_per_month") > 0:
        cards = max(1, math.ceil(lo("card_purchases_per_month") - 1e-9))
        spend = min(CARD_SPEND.high * income, COST_CAP * income)
        out.append(_Postings("card_purchases_per_month", "CARD_PURCHASE", largest=_LARGE_POSTING * spend / cards))
    if hi("atm_withdrawals_per_month") > 0:
        out.append(_Postings("atm_withdrawals_per_month", "ATM_WITHDRAWAL", largest=float(max(_ATM_AMOUNTS))))
    out.append(_Postings("housing_payment", "BILL_PAY", largest=hi("housing_payment")))
    if hi("check_deposits_per_month") > 0:
        out.append(_Postings("check_deposits_per_month", "CHECK_DEPOSIT", largest=_LARGE_POSTING * _CHECK_MEAN))
    if hi("foreign_wires_per_year") > 0:
        wire = WIRE_AMOUNT.high * income * _WIRE_SIZE_HIGH
        out += [_Postings("foreign_wires_per_year", code, largest=wire) for code in ("WIRE_IN", "WIRE_OUT")]
    return out


def _limit_problems(t: SegmentTemplate, institution: Profile) -> list[str]:
    """Every posting a profile drawn at the template's high end makes must fit the institution's
    caps, so no ordinary posting is dropped and the rows keep to the profile (R89, R91).

    Receipts are split over distinct days finely enough to stay under the caps (as
    ``world.rules.Receipts`` does), so they only fail when a month has too few days for the
    split; other postings fail when one posting is over the daily or per-transaction cap.
    """
    out: list[str] = []
    who = "individual" if t.customer_type != BUSINESS else "business"
    for p in _high_end_postings(t):
        if p.code not in institution.offered or (p.monthly <= 0 and p.largest <= 0):
            continue
        limit = institution.limit(p.code, t.customer_type)
        caps = [(c, w) for c, w in ((limit.daily, "a day per account"), (limit.per_transaction, "per transaction"))
                if c is not None]
        if not caps:
            continue
        cap, per = min(caps, key=lambda c: c[0])
        cap_f = float(cap)
        label = SETTINGS[p.key].label
        if p.monthly > 0:
            days = (len(institution.teller_days) * 4 if CODES[p.code].channel in BRANCH_CHANNELS
                    else _MIN_WEEKDAYS)
            if math.ceil(p.monthly / (CAP_HEADROOM * cap_f)) > days:
                out.append(
                    f"{label}: at the high end about ${p.monthly:,.0f} a month arrives as {PLAIN_NAMES[p.code]} "
                    f"postings, more than the deposit limit of ${cap_f:,.0f} {per} lets one account take "
                    f"over the {days} days a month can have (about ${CAP_HEADROOM * cap_f * days:,.0f}); lower "
                    f"the high value of {label.lower()} or of the "
                    f"{SETTINGS['monthly_revenue' if t.customer_type == BUSINESS else 'monthly_income'].label.lower()}"
                )
        elif p.largest > cap_f:
            out.append(
                f"{label}: at the high end one {PLAIN_NAMES[p.code]} posting comes to about ${p.largest:,.0f}, "
                f"more than this institution's limit of ${cap_f:,.0f} {per} for {who} customers, so those "
                f"postings would be dropped; lower the high value of {label.lower()} or the related amounts"
            )
    return out


def _count_problems(key: str, r: Range, name: str) -> list[str]:
    """A count needs a whole number inside its range, or no customer can be drawn from it."""
    if key in _COUNT_KEYS and _sound(r) and math.ceil(r.low - 1e-9) > math.floor(r.high + 1e-9):
        return [(f"{name}: no whole number lies between {_num(r.low)} and {_num(r.high)}; "
                 "widen the range to include one")]
    return []


def _planned_problems(t: SegmentTemplate) -> list[str]:
    generated = t.kinds()
    return [f"Planned {_KIND_NAMES[k]} activity never happens in this segment: no setting is above zero "
            "for it" for k in sorted(t.planned_kinds - generated)]


def _sound(r: Range) -> bool:
    return math.isfinite(r.low) and math.isfinite(r.high) and 0 <= r.low <= r.high


def _num(x: float) -> str:
    return str(int(x)) if x == int(x) else f"{x:g}"
