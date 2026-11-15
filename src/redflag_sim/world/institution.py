"""The institution profile: offered transaction types, hard limits per customer type, teller hours.

One profile per institution (R67–R70). The world core enforces it on every posting and on
``build()``; the parent re-checks exported CSVs against it (R73). It is a guardrail on
generated data only: cards, detectors and detector authors never see it.

This module imports only ``world.codes`` and ``world.money`` (``world.core`` imports it).

YAML shape (``institution.yaml``)::

    version: 3
    offered: [CASH_DEPOSIT, ...]                  # the standard codes this institution offers
    limits:                                       # blank / missing means no cap
      ATM_WITHDRAWAL: {individual: {daily: 1000}, business: {daily: 1000}}
    teller_hours: {days: [Mon, Tue, Wed, Thu, Fri, Sat], open: 8, close: 18}   # [open, close)
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from redflag_sim.world.codes import CODES
from redflag_sim.world.money import to_cents

CUSTOMER_TYPES = ("individual", "business")
INSTITUTION_ERROR_PREFIX = "institution profile: "
#: Types the default normal-model rules depend on (salary, rent, card spend, business income
#: and costs). Switching them off would break background activity, so v1 keeps them on.
ALWAYS_OFFERED = frozenset({"PAYROLL", "BILL_PAY", "CARD_PURCHASE", "ACH_CREDIT", "ACH_DEBIT"})
#: Types that must be offered (or not) together.
PAIRED = (("INTERNAL_TRANSFER_IN", "INTERNAL_TRANSFER_OUT"),)
LIMIT_KINDS = ("daily", "per_transaction")
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAY_WORDS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

PLAIN_NAMES: dict[str, str] = {
    "CASH_DEPOSIT": "Cash deposit at a teller",
    "CASH_WITHDRAWAL": "Cash withdrawal at a teller",
    "ATM_WITHDRAWAL": "ATM withdrawal",
    "CHECK_DEPOSIT": "Check deposit",
    "WIRE_IN": "Incoming wire",
    "WIRE_OUT": "Outgoing wire",
    "ACH_CREDIT": "ACH credit",
    "ACH_DEBIT": "ACH debit",
    "PAYROLL": "Payroll deposit",
    "BILL_PAY": "Online bill payment",
    "CARD_PURCHASE": "Card purchase",
    "P2P_IN": "Person-to-person transfer in",
    "P2P_OUT": "Person-to-person transfer out",
    "INTERNAL_TRANSFER_IN": "Transfer in from another account here",
    "INTERNAL_TRANSFER_OUT": "Transfer out to another account here",
}

_DEFAULT_LIMITS = {
    ("ATM_WITHDRAWAL", "individual"): ("1000", None),
    ("ATM_WITHDRAWAL", "business"): ("1000", None),
    ("CARD_PURCHASE", "individual"): ("5000", None),
    ("CARD_PURCHASE", "business"): ("10000", None),
    ("P2P_OUT", "individual"): ("2500", None),
    ("P2P_OUT", "business"): ("10000", None),
}


class ProfileError(ValueError):
    """An institution profile that is malformed; the message names the field."""


@dataclass(frozen=True)
class Limit:
    daily: Decimal | None = None
    per_transaction: Decimal | None = None


@dataclass(frozen=True)
class Profile:
    version: int
    offered: frozenset[str]
    #: ``(code, customer_type) -> Limit``; only offered codes with at least one cap.
    limits: Mapping[tuple[str, str], Limit] = field(default_factory=dict)
    teller_days: frozenset[int] = frozenset(range(6))  # Monday = 0
    teller_open: int = 8
    teller_close: int = 18

    # ------------------------------------------------------------ construction
    @classmethod
    def default(cls) -> Profile:
        limits = {
            key: Limit(daily=to_cents(d), per_transaction=None if t is None else to_cents(t))
            for key, (d, t) in _DEFAULT_LIMITS.items()
        }
        return cls(version=0, offered=frozenset(CODES), limits=limits)

    @classmethod
    def from_dict(cls, data: Any) -> Profile:
        if not isinstance(data, Mapping):
            raise ProfileError("the institution profile must be a mapping with offered, limits and teller_hours")
        version = data.get("version", 0)
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            raise ProfileError(f"version must be a whole number, got {version!r}")
        offered = _offered(data.get("offered", list(CODES)))
        limits = _limits(data.get("limits") or {}, offered)
        days, open_, close = _teller(data.get("teller_hours"))
        return cls(version=version, offered=offered, limits=limits,
                   teller_days=days, teller_open=open_, teller_close=close)

    def to_dict(self) -> dict[str, Any]:
        limits: dict[str, dict[str, dict[str, Any]]] = {}
        for code in CODES:
            if code not in self.offered:
                continue
            for ctype in CUSTOMER_TYPES:
                limit = self.limits.get((code, ctype))
                if limit is None or limit == Limit():
                    continue
                entry = {k: _number(getattr(limit, k)) for k in LIMIT_KINDS if getattr(limit, k) is not None}
                limits.setdefault(code, {})[ctype] = entry
        return {
            "version": self.version,
            "offered": [c for c in CODES if c in self.offered],
            "limits": limits,
            "teller_hours": {
                "days": [DAY_NAMES[d] for d in sorted(self.teller_days)],
                "open": self.teller_open,
                "close": self.teller_close,
            },
        }

    def sha256(self) -> str:
        """Hash of the content (not the version), so equal settings hash equally."""
        content = {k: v for k, v in self.to_dict().items() if k != "version"}
        return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()

    def with_version(self, version: int) -> Profile:
        return Profile(version, self.offered, dict(self.limits), self.teller_days, self.teller_open,
                       self.teller_close)

    # ------------------------------------------------------------ queries
    def limit(self, code: str, customer_type: str) -> Limit:
        if code not in self.offered:
            return Limit()
        return self.limits.get((code, customer_type), Limit())

    def is_teller_time(self, ts: datetime) -> bool:
        return ts.weekday() in self.teller_days and self.teller_open <= ts.hour < self.teller_close

    def teller_hours_text(self) -> str:
        return f"{_days_text(self.teller_days)} {self.teller_open:02d}:00–{self.teller_close:02d}:00"


# ------------------------------------------------------------------ parsing helpers
def _offered(raw: Any) -> frozenset[str]:
    if not isinstance(raw, list | tuple):
        raise ProfileError(f"offered must be a list of transaction types, got {raw!r}")
    unknown = [c for c in raw if c not in CODES]
    if unknown:
        raise ProfileError(f"offered lists unknown transaction type(s): {', '.join(map(str, unknown))}")
    offered = frozenset(raw)
    missing = sorted(ALWAYS_OFFERED - offered)
    if missing:
        raise ProfileError(
            f"offered must include {', '.join(missing)}: everyday activity depends on "
            "these types, so they can't be switched off"
        )
    for pair in PAIRED:
        if len(offered & set(pair)) == 1:
            raise ProfileError(f"offered must include both or neither of {' and '.join(pair)}")
    return offered


def _amount(raw: Any, where: str) -> Decimal | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        raise ProfileError(f"{where} must be a dollar amount, got {raw!r}")
    try:
        value = to_cents(raw)
    except (InvalidOperation, ValueError):
        raise ProfileError(f"{where} must be a dollar amount, got {raw!r}") from None
    if value <= 0:
        raise ProfileError(f"{where} must be more than $0 (leave it blank for no cap), got {raw!r}")
    return value


def _limits(raw: Any, offered: frozenset[str]) -> dict[tuple[str, str], Limit]:
    if not isinstance(raw, Mapping):
        raise ProfileError(f"limits must map transaction types to customer types, got {raw!r}")
    out: dict[tuple[str, str], Limit] = {}
    for code, per_type in raw.items():
        if code not in CODES:
            raise ProfileError(f"limits name an unknown transaction type: {code}")
        if per_type is None:
            continue
        if not isinstance(per_type, Mapping):
            raise ProfileError(f"limits.{code} must map customer types to limits")
        for ctype, entry in per_type.items():
            if ctype not in CUSTOMER_TYPES:
                raise ProfileError(f"limits.{code} names an unknown customer type: {ctype} "
                                   f"(expected {' or '.join(CUSTOMER_TYPES)})")
            if entry is None:
                continue
            if not isinstance(entry, Mapping):
                raise ProfileError(f"limits.{code}.{ctype} must hold daily and/or per_transaction")
            extra = [k for k in entry if k not in LIMIT_KINDS]
            if extra:
                raise ProfileError(f"limits.{code}.{ctype} has unknown field(s): {', '.join(map(str, extra))}")
            limit = Limit(
                daily=_amount(entry.get("daily"), f"limits.{code}.{ctype}.daily"),
                per_transaction=_amount(entry.get("per_transaction"), f"limits.{code}.{ctype}.per_transaction"),
            )
            if code in offered and limit != Limit():  # limits on a switched-off type are ignored
                out[(code, ctype)] = limit
    return out


def _teller(raw: Any) -> tuple[frozenset[int], int, int]:
    if raw is None:
        return frozenset(range(6)), 8, 18
    if not isinstance(raw, Mapping):
        raise ProfileError("teller_hours must hold days, open and close")
    days_raw = raw.get("days", list(DAY_NAMES[:6]))
    if not isinstance(days_raw, list | tuple):
        raise ProfileError(f"teller_hours.days must be a list of day names, got {days_raw!r}")
    days = set()
    for name in days_raw:
        if name not in DAY_NAMES:
            raise ProfileError(f"teller_hours.days has an unknown day {name!r} (use {', '.join(DAY_NAMES)})")
        days.add(DAY_NAMES.index(name))
    if not days:
        raise ProfileError("teller_hours.days must name at least one day")
    open_, close = raw.get("open", 8), raw.get("close", 18)
    for key, value in (("open", open_), ("close", close)):
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 24:
            raise ProfileError(f"teller_hours.{key} must be a whole hour from 0 to 24, got {value!r}")
    if open_ >= close:
        raise ProfileError(f"teller_hours: open ({open_}) must be before close ({close})")
    return frozenset(days), open_, close


def _number(value: Decimal) -> int | float:
    return int(value) if value == value.to_integral_value() else float(value)


def _days_text(days: frozenset[int]) -> str:
    ordered = sorted(days)
    if not ordered:
        return "no days"
    if ordered == list(range(ordered[0], ordered[-1] + 1)) and len(ordered) > 2:
        return f"{DAY_WORDS[ordered[0]]}–{DAY_WORDS[ordered[-1]]}"
    return ", ".join(DAY_WORDS[d] for d in ordered)


def dollars(value: Decimal) -> str:
    return f"${value:,.0f}" if value == value.to_integral_value() else f"${value:,.2f}"


# ------------------------------------------------------------------ files
def load_profile(path: Path) -> Profile:
    import yaml

    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ProfileError(f"{Path(path).name} is not valid YAML: {exc}") from None
    return Profile.from_dict(data)


def save_profile(profile: Profile, path: Path) -> None:
    import yaml

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(yaml.safe_dump(profile.to_dict(), sort_keys=False), encoding="utf-8")
    tmp.replace(path)


# ------------------------------------------------------------------ the breach checks
def posting_problem(
    profile: Profile, code: str, amount: Decimal, ts: datetime, customer_type: str, *, branch_channel: bool
) -> str | None:
    """Why one posting is not allowed here (not offered, over a per-transaction cap, teller hours)."""
    name = PLAIN_NAMES.get(code, code)
    if code not in profile.offered:
        return (f"{INSTITUTION_ERROR_PREFIX}{name} ({code}) is not offered at this institution; "
                "use another channel the institution offers")
    cap = profile.limit(code, customer_type).per_transaction
    if cap is not None and amount > cap:
        return (f"{INSTITUTION_ERROR_PREFIX}{code} of {amount} is over the {dollars(cap)} per transaction "
                f"limit for {customer_type} customers; split it into smaller amounts or use another channel")
    if branch_channel and not profile.is_teller_time(ts):
        return (f"{INSTITUTION_ERROR_PREFIX}{code} at {ts.isoformat()} is outside teller hours "
                f"({profile.teller_hours_text()}); move it into teller hours")
    return None


def daily_problems(
    profile: Profile, postings: Iterable[tuple[str, str, str, Decimal, date]]
) -> list[str]:
    """Daily-limit breaches: one message per account, day and code that goes over.

    ``postings`` are ``(account_id, customer_type, code, amount, day)`` in time order.
    """
    totals: dict[tuple[str, date, str], Decimal] = {}
    reported: set[tuple[str, date, str]] = set()
    problems = []
    for account_id, ctype, code, amount, day in postings:
        cap = profile.limit(code, ctype).daily
        if cap is None:
            continue
        key = (account_id, day, code)
        totals[key] = totals.get(key, Decimal(0)) + amount
        if totals[key] > cap and key not in reported:
            reported.add(key)
            problems.append(
                f"{INSTITUTION_ERROR_PREFIX}{PLAIN_NAMES.get(code, code)} ({code}) on {day} adds up to more than "
                f"the {dollars(cap)} a day per account allowed for {ctype} customers (account {account_id}); "
                "spread them over more days or use another channel"
            )
    return problems


def prompt_text(profile: Profile) -> str:
    """The profile as Markdown bullets, for example authors and the generator."""
    lines = []
    off = [c for c in CODES if c not in profile.offered]
    if off:
        lines.append("- Not offered at this institution (never post these): "
                     + ", ".join(f"`{c}`" for c in off))
    else:
        lines.append("- Every standard transaction type is offered.")
    for code in CODES:
        parts = []
        for ctype in CUSTOMER_TYPES:
            limit = profile.limit(code, ctype)
            caps = []
            if limit.daily is not None:
                caps.append(f"{dollars(limit.daily)} a day per account")
            if limit.per_transaction is not None:
                caps.append(f"{dollars(limit.per_transaction)} per transaction")
            if caps:
                parts.append(f"{ctype}: {' and '.join(caps)}")
        if parts:
            lines.append(f"- `{code}` limits ({'; '.join(parts)}). Spread larger sums over more days "
                         "or use another offered channel.")
    lines.append(f"- Teller cash (CASH channel) only {profile.teller_hours_text()}, at a known branch.")
    return "\n".join(lines)
