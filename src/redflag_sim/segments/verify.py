"""Check a customer's generated rows against their true profile (R91).

Measured on the customer's own accounts' exported rows, after any postings the institution
profile dropped, so a dropped posting shows up as a shortfall (a mismatch), never as a silent
gap. Only whole calendar months count: those inside ``period`` when the caller gives it,
else the months between the first and last month the rows touch (those two may be partial).
A measured month with none of the customer's rows is a mismatch of its own.
Months that touch an ``exclude`` window (e.g. a red flag's window) are skipped.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from redflag_sim.segments.truth import TrueProfile
from redflag_sim.segments.vocabulary import BUSINESS, RECEIPT_SHARE_KEYS, SETTINGS
from redflag_sim.world.rules import season_factor

PAYROLL_MEMO = "PAYROLL"
RECEIPT_CODES = dict(zip(("CASH_DEPOSIT", "ACH_CREDIT", "CHECK_DEPOSIT"), RECEIPT_SHARE_KEYS, strict=True))
#: Shares are compared on an absolute scale no finer than this, so a 2% share isn't judged to the cent.
_SHARE_FLOOR = 0.1

Window = tuple[date, date]


@dataclass
class _Measure:
    months: list[date] = field(default_factory=list)
    totals: Counter[str] = field(default_factory=Counter)
    counts: Counter[str] = field(default_factory=Counter)
    suppliers: set[str] = field(default_factory=set)
    #: Measured months holding at least one of the customer's rows.
    active: set[date] = field(default_factory=set)


def _month(d: date) -> date:
    return d.replace(day=1)


def _next(m: date) -> date:
    return m.replace(year=m.year + 1, month=1) if m.month == 12 else m.replace(month=m.month + 1)


def _month_end(m: date) -> date:
    return date.fromordinal(_next(m).toordinal() - 1)


def _measure(
    rows: Sequence[Mapping[str, str]], account_ids: Collection[str], exclude: Sequence[Window],
    period: Window | None,
) -> _Measure:
    ids = set(account_ids)
    own = [r for r in rows if r["account_id"] in ids]
    out = _Measure()
    if period is not None:
        p0, p1 = period
        first = _month(p0) if p0.day == 1 else _next(_month(p0))
        last = _month(p1) if p1 == _month_end(_month(p1)) else _prev(_month(p1))
    elif own:
        days = [datetime.fromisoformat(r["ts"]).date() for r in own]
        first, last = _next(_month(min(days))), _prev(_month(max(days)))
    else:
        return out
    m = first
    while m <= last:
        if not any(w0 <= _month_end(m) and m <= w1 for w0, w1 in exclude):
            out.months.append(m)
        m = _next(m)
    measured = set(out.months)
    for r in own:
        if _month(datetime.fromisoformat(r["ts"]).date()) not in measured:
            continue
        out.active.add(_month(datetime.fromisoformat(r["ts"]).date()))
        code, amount = r["code"], float(Decimal(r["amount"]))
        foreign = r.get("counterparty_country") not in (None, "", "US")
        out.totals[code] += amount
        out.counts[code] += 1
        if code == "ACH_DEBIT" and r.get("memo") == PAYROLL_MEMO:
            out.totals["payroll_out"] += amount
        elif code in ("ACH_DEBIT", "WIRE_OUT"):
            out.totals["supplier_payments"] += amount
            out.suppliers.add(r.get("counterparty_name") or "")
            if code == "WIRE_OUT" and foreign:
                out.totals["foreign_supplier_payments"] += amount
        if code in ("WIRE_IN", "WIRE_OUT") and foreign:
            out.counts["foreign_wires"] += 1
    return out


def _prev(m: date) -> date:
    return m.replace(year=m.year - 1, month=12) if m.month == 1 else m.replace(month=m.month - 1)


def _ratio(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


def _summary(m: _Measure) -> dict[str, float]:
    n = len(m.months)
    out: dict[str, float] = {"months": float(n)}
    if not n:
        return out
    for code, total in m.totals.items():
        out[f"{code}_total"] = total / n
    for code, count in m.counts.items():
        out[f"{code}_count"] = count / n
    receipts = sum(m.totals[c] for c in RECEIPT_CODES)
    out["receipts_total"] = receipts / n
    for code, key in RECEIPT_CODES.items():
        out[key] = _ratio(m.totals[code], receipts)
    income = m.totals["PAYROLL"] + m.totals["CASH_DEPOSIT"]
    out["income_total"] = income / n
    out["cash_income_share"] = _ratio(m.totals["CASH_DEPOSIT"], income)
    out["foreign_supplier_share"] = _ratio(m.totals["foreign_supplier_payments"], m.totals["supplier_payments"])
    out["suppliers"] = float(len(m.suppliers))
    out["foreign_wires_per_year"] = m.counts["foreign_wires"] * 12 / n
    return out


def realized(
    rows: Sequence[Mapping[str, str]],
    account_ids: Collection[str],
    *,
    exclude: Sequence[Window] = (),
    period: Window | None = None,
) -> dict[str, float]:
    """Per-month averages, shares and counts measured on the customer's own rows.

    Keys: ``months``; ``<CODE>_total`` and ``<CODE>_count`` per month; ``receipts_total``,
    ``income_total``, ``payroll_out_total``, ``supplier_payments_total`` per month; the receipt
    shares, ``cash_income_share`` and ``foreign_supplier_share``; ``suppliers`` (distinct payees
    of supplier payments over the measured months) and ``foreign_wires_per_year``.
    """
    return _summary(_measure(rows, account_ids, exclude, period))


def mismatches(
    profile: TrueProfile,
    rows: Sequence[Mapping[str, str]],
    account_ids: Collection[str],
    *,
    exclude: Sequence[Window] = (),
    tolerance: float = 0.25,
    period: Window | None = None,
) -> list[str]:
    """Plain-language differences between the profile's facts and its rows; empty means they agree."""
    measure = _measure(rows, account_ids, exclude, period)
    got = _summary(measure)
    if not measure.months:
        return ["No whole month of ordinary activity to measure (outside the excluded windows)"]
    f = profile.facts
    found: list[str] = []
    empty = [m for m in measure.months if m not in measure.active]
    if empty:  # every profile has monthly activity; a silent month means the history stopped or paused
        found.append(f"No ordinary activity in {len(empty)} month(s) of the period ("
                     f"{', '.join(m.strftime('%Y-%m') for m in empty)})")

    def amount(label: str, fact: float, real: float) -> None:
        if abs(real - fact) > tolerance * max(abs(fact), 1.0):
            found.append(f"{label}: the profile says about ${fact:,.0f} a month, the rows show ${real:,.0f}")

    def count(label: str, fact: float, real: float, unit: str = "a month") -> None:
        if abs(real - fact) > tolerance * max(abs(fact), 1.0):
            found.append(f"{label}: the profile says {fact:g} {unit}, the rows show {real:.1f}")

    def share(key: str, real: float) -> None:
        fact = float(f[key])
        if abs(real - fact) > tolerance * max(fact, _SHARE_FLOOR):
            found.append(f"{SETTINGS[key].label}: the profile says {fact:.0%}, the rows show {real:.0%}")

    if profile.customer_type == BUSINESS:
        season = sum(season_factor(str(f.get("seasonality", "none")), m.month) for m in measure.months)
        amount(SETTINGS["monthly_revenue"].label, float(f["monthly_revenue"]) * season / len(measure.months),
               got["receipts_total"])
        for key in RECEIPT_SHARE_KEYS:
            share(key, got[key])
        amount("Monthly payroll", float(f["monthly_payroll"]), got.get("payroll_out_total", 0.0))
        amount("Monthly supplier payments", float(f["monthly_supplier_payments"]),
               got.get("supplier_payments_total", 0.0))
        share("foreign_supplier_share", got["foreign_supplier_share"])
        count(SETTINGS["regular_suppliers"].label, float(f["regular_suppliers"]), got["suppliers"], "in all")
        amount(SETTINGS["rent"].label, float(f["rent"]), got.get("BILL_PAY_total", 0.0))
        return found

    amount(SETTINGS["monthly_income"].label, float(f["monthly_income"]), got["income_total"])
    share("cash_income_share", got["cash_income_share"])
    count(SETTINGS["card_purchases_per_month"].label, float(f["card_purchases_per_month"]),
          got.get("CARD_PURCHASE_count", 0.0))
    count(SETTINGS["atm_withdrawals_per_month"].label, float(f["atm_withdrawals_per_month"]),
          got.get("ATM_WITHDRAWAL_count", 0.0))
    amount(SETTINGS["housing_payment"].label, float(f["housing_payment"]), got.get("BILL_PAY_total", 0.0))
    count(SETTINGS["check_deposits_per_month"].label, float(f["check_deposits_per_month"]),
          got.get("CHECK_DEPOSIT_count", 0.0))
    per_year, seen = float(f["foreign_wires_per_year"]), measure.counts["foreign_wires"]
    expected = per_year * len(measure.months) / 12
    if (per_year == 0 and seen) or (expected >= 3 and seen == 0):
        found.append(f"{SETTINGS['foreign_wires_per_year'].label}: the profile says {per_year:g} a year, "
                     f"the rows show {seen} in {len(measure.months)} months")
    return found
