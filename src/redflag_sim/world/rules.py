"""Normal-model rules: named generators of everyday postings.

A rule proposes postings for one period (a calendar month for the normal model,
the window for an intervention). It draws every random value through its
``RuleContext``, whose scope is ``<customer>/<period>/<rule>``, so rules never
share randomness and a change to one rule leaves the others untouched.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol

from faker import Faker

from redflag_sim.world.codes import BRANCH_CHANNELS, CODES, Direction
from redflag_sim.world.core import WorldInvariantError
from redflag_sim.world.draws import (
    Choice,
    Distribution,
    Fixed,
    IntRange,
    LogNormal,
    Normal,
    Poisson,
    Uniform,
)

if TYPE_CHECKING:
    from redflag_sim.world.core import Account, Customer, Transaction, World


class Rule(Protocol):
    name: str

    def propose(self, ctx: RuleContext) -> Iterable[Transaction]: ...


@dataclass(frozen=True)
class RuleContext:
    """What a rule may see and use while proposing postings for one period."""

    world: World
    customer: Customer
    account: Account
    accounts: tuple[Account, ...]
    start: date
    end: date
    scope: str
    stable_scope: str
    evidence: str | None = None
    #: Normal-model contexts cover a whole month and are filtered to the model's
    #: range afterwards, so the account-open check is applied after filtering.
    check_open_date: bool = True
    #: Normal-model postings the institution profile forbids are dropped by
    #: ``generate_postings`` instead of raising; intervention postings always raise.
    enforce_institution: bool = True

    def draw(self, name: str, dist: Distribution) -> Any:
        """A draw scoped to this period: ``<scope>/<name>``."""
        return self.world.draw(f"{self.scope}/{name}", dist)

    def stable_draw(self, name: str, dist: Distribution) -> Any:
        """A draw scoped to the customer and rule only, constant across periods."""
        return self.world.draw(f"{self.stable_scope}/{name}", dist)

    def stable_fake(self, name: str) -> Faker:
        return self.world.draws.fake(f"{self.stable_scope}/{name}")

    def fake(self, name: str) -> Faker:
        """A Faker seeded for ``<scope>/<name>``; use it for one value."""
        return self.world.draws.fake(f"{self.scope}/{name}")

    def days(self) -> list[date]:
        return [self.start + timedelta(days=i) for i in range((self.end - self.start).days + 1)]

    def business_days(self) -> list[date]:
        """Days in the period when tellers work (the institution's teller days; default Mon–Sat)."""
        teller_days = self.world.institution.teller_days
        return [d for d in self.days() if d.weekday() in teller_days]

    def pick(self, name: str, options: list[Any]) -> Any:
        """Pick one option by a uniform draw, so the draw survives a change in options."""
        if not options:
            raise ValueError(f"no options to pick from for {self.scope}/{name}")
        u = self.draw(name, Uniform(0, 1))
        return options[min(int(u * len(options)), len(options) - 1)]

    def time_on(self, name: str, day: date, start_hour: int, end_hour: int) -> datetime:
        """A time of day in [start_hour, end_hour), to the minute."""
        minute = int(self.draw(name, Uniform(start_hour * 60, end_hour * 60)))
        return datetime.combine(day, time(minute // 60, minute % 60))

    def teller_time(self, name: str, day: date, start_hour: int, end_hour: int) -> datetime:
        """Like ``time_on``, kept inside the institution's teller hours.

        The window is narrowed to the teller hours (default 08:00–18:00), so the default
        profile draws exactly what ``time_on`` would; if the two don't overlap, the teller
        hours are used.
        """
        profile = self.world.institution
        lo, hi = max(start_hour, profile.teller_open), min(end_hour, profile.teller_close)
        if lo >= hi:
            lo, hi = profile.teller_open, profile.teller_close
        return self.time_on(name, day, lo, hi)

    def post(
        self,
        name: str,
        account: Account,
        direction: Direction,
        code: str,
        amount: float | Decimal,
        ts: datetime | str,
        **details: Any,
    ) -> Transaction:
        """Build a validated posting keyed ``<scope>/<name>``, tagged with this context's evidence."""
        return self.world.make_posting(
            account, direction, code, amount, ts,
            key=f"{self.scope}/{name}", evidence=self.evidence,
            check_open_date=self.check_open_date, enforce_institution=self.enforce_institution, **details,
        )


def _weekday_on_or_after(day: date) -> date:
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


@dataclass(frozen=True)
class Salary:
    """Payroll credited twice a month at 06:00, rolled forward to Monday if it falls on a weekend."""

    amount: Distribution = Normal(2_400, 300, low=1_500)
    pay_days: tuple[int, ...] = (1, 15)
    name: str = "salary"

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        amount = ctx.stable_draw("amount", self.amount)
        if amount <= 0:  # a profile with no payroll income keeps the rule (and its name) but posts nothing
            return []
        employer = ctx.stable_fake("employer").company()
        postings = []
        for i, pay_day in enumerate(self.pay_days):
            # A weekend pay day rolls forward to Monday, which keeps it in its month.
            day = _weekday_on_or_after(ctx.start.replace(day=pay_day))
            postings.append(
                ctx.post(
                    f"pay{i}", ctx.account, "credit", "PAYROLL", amount,
                    datetime.combine(day, time(6, 0)), counterparty_name=employer,
                    counterparty_country="US",
                )
            )
        return postings


@dataclass(frozen=True)
class Rent:
    """Monthly rent paid online on the 3rd–5th of the month, after the first payroll."""

    amount: Distribution = Normal(1_300, 250, low=600, high=1_800)
    name: str = "rent"

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        amount = ctx.stable_draw("amount", self.amount)
        if amount <= 0:  # a profile with no rent or housing payment keeps the rule (and its name)
            return []
        landlord = ctx.stable_fake("landlord").company()
        # Days 3–5: after the first payroll, which rolls forward to the 3rd at the latest.
        day = ctx.pick("day", ctx.days()[2:5])
        return [
            ctx.post(
                "payment", ctx.account, "debit", "BILL_PAY", amount,
                ctx.time_on("time", day, 8, 12), counterparty_name=landlord,
                counterparty_country="US",
            )
        ]


MERCHANTS = (
    "Corner Grocery", "City Pharmacy", "Fuel Stop", "Main St Diner", "Online Retail",
    "Hardware Depot", "Coffee House", "Transit Authority", "Streaming Service", "Pet Supplies",
)


class _Allowance:
    """What a rule may still post of one code per day on its account under the institution's caps.

    A rule whose amounts are unbounded (log-normal) uses it to hold a rare large draw under the
    per-transaction and daily caps, where it would otherwise be dropped. Amounts already under
    the caps pass unchanged.
    """

    def __init__(self, ctx: RuleContext, code: str) -> None:
        limit = ctx.world.institution.limit(code, ctx.customer.type)
        self.per = None if limit.per_transaction is None else float(limit.per_transaction)
        self.daily = None if limit.daily is None else float(limit.daily)
        self.used: dict[date, float] = {}

    def fit(self, amount: float, day: date) -> float | None:
        """``amount`` (or the most the caps leave, to the cent below) for a posting on ``day``; None when
        less than a dollar is left."""
        room = [c for c in (self.per, None if self.daily is None else self.daily - self.used.get(day, 0.0))
                if c is not None]
        if room and amount > min(room):
            amount = math.floor(min(room) * 100) / 100
        if amount < 1.0:
            return None
        self.used[day] = self.used.get(day, 0.0) + round(amount, 2)
        return amount


@dataclass(frozen=True)
class CardSpend:
    """Everyday card purchases between 08:00 and 22:00.

    ``capped`` holds each purchase under the institution's card caps (profiled customers), instead
    of leaving a rare large one to be dropped.
    """

    count: Distribution = Poisson(18)
    amount: Distribution = LogNormal(median=32, sigma=0.8)
    name: str = "card_spend"
    capped: bool = False

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        days = ctx.days()
        postings = []
        allowance = _Allowance(ctx, "CARD_PURCHASE") if self.capped else None
        for i in range(ctx.draw("count", self.count)):
            day = ctx.pick(f"p{i}/day", days)
            amount: float | None = max(ctx.draw(f"p{i}/amount", self.amount), 1.0)
            if allowance is not None:
                amount = allowance.fit(amount, day)
                if amount is None:
                    continue
            postings.append(
                ctx.post(
                    f"p{i}", ctx.account, "debit", "CARD_PURCHASE",
                    amount,
                    ctx.time_on(f"p{i}/time", day, 8, 22),
                    counterparty_name=ctx.draw(f"p{i}/merchant", Choice(MERCHANTS)),
                    counterparty_country="US",
                )
            )
        return postings


@dataclass(frozen=True)
class OccasionalCash:
    """Now and then, a modest cash deposit at the home branch."""

    probability: float = 0.3
    amount: Distribution = Uniform(100, 900)
    name: str = "cash_deposits"

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        if ctx.draw("happens", Uniform(0, 1)) >= self.probability:
            return []
        days = ctx.business_days()
        if not days:
            return []
        day = ctx.pick("day", days)
        return [
            ctx.post(
                "deposit", ctx.account, "credit", "CASH_DEPOSIT",
                ctx.draw("amount", self.amount), ctx.teller_time("time", day, 9, 17),
            )
        ]


@dataclass(frozen=True)
class AtmWithdrawal:
    """A few ATM withdrawals a month in round amounts."""

    count: Distribution = Poisson(3)
    amount: Distribution = Choice((40, 60, 80, 100, 200))
    name: str = "atm_withdrawals"

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        days = ctx.days()
        return [
            ctx.post(
                f"w{i}", ctx.account, "debit", "ATM_WITHDRAWAL",
                ctx.draw(f"w{i}/amount", self.amount),
                ctx.time_on(f"w{i}/time", ctx.pick(f"w{i}/day", days), 7, 23),
            )
            for i in range(ctx.draw("count", self.count))
        ]


DEFAULT_RETAIL_RULES: tuple[Rule, ...] = (
    Salary(),
    Rent(),
    CardSpend(),
    OccasionalCash(),
    AtmWithdrawal(),
)


# --------------------------------------------------------------- intervention rules
@dataclass(frozen=True)
class CashDeposits:
    """A series of teller cash deposits spread over the period's business days.

    Each deposit's slot, time and amount are separate named draws, so a change
    to the window moves deposits without changing their amounts.
    """

    count: int
    amount: Distribution
    branch_states: tuple[str, ...] | None = None
    across_accounts: bool = False
    name: str = "cash_deposit_series"

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        days = ctx.business_days()
        if not days:
            raise WorldInvariantError(f"{self.name}: no teller days between {ctx.start} and {ctx.end}")
        branches = None
        if self.branch_states is not None:
            branches = [b.branch_id for b in ctx.world.branches if b.state in self.branch_states]
            if not branches:
                raise WorldInvariantError(
                    f"{self.name}: no branch in states {self.branch_states}; "
                    f"available: {sorted({b.state for b in ctx.world.branches})}"
                )
        postings = []
        for i in range(self.count):
            account = ctx.pick(f"dep{i}/account", list(ctx.accounts)) if self.across_accounts else ctx.account
            postings.append(
                ctx.post(
                    f"dep{i}", account, "credit", "CASH_DEPOSIT",
                    ctx.draw(f"dep{i}/amount", self.amount),
                    ctx.teller_time(f"dep{i}/time", ctx.pick(f"dep{i}/day", days), 9, 17),
                    branch_id=ctx.pick(f"dep{i}/branch", branches) if branches else None,
                )
            )
        return postings


@dataclass(frozen=True)
class Payments:
    """``count`` postings of one code spread over the period (generic in- or outflow)."""

    name: str
    code: str
    count: int
    amount: Distribution = Fixed(100)
    counterparty_country: str | None = "US"
    #: Hold each posting under the institution's caps for this code (profiled customers).
    capped: bool = False

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        spec = CODES[self.code]
        at_branch = spec.channel in BRANCH_CHANNELS
        days = ctx.business_days() if at_branch else ctx.days()
        if not days:
            return []
        when = ctx.teller_time if at_branch else ctx.time_on
        allowance = _Allowance(ctx, self.code) if self.capped else None
        postings = []
        for i in range(self.count):
            details: dict[str, Any] = {}
            if not at_branch:
                details = {
                    "counterparty_name": ctx.fake(f"p{i}/party").company(),
                    "counterparty_country": self.counterparty_country,
                }
            amount: float | None = ctx.draw(f"p{i}/amount", self.amount)
            day = ctx.pick(f"p{i}/day", days)
            if allowance is not None:
                amount = allowance.fit(amount, day)
                if amount is None:
                    continue
            postings.append(
                ctx.post(
                    f"p{i}", ctx.account, spec.direction, self.code,
                    amount,
                    when(f"p{i}/time", day, 9, 17),
                    **details,
                )
            )
        return postings


#: Everyday activity of a small business: card-terminal settlements, supplier and
#: payroll ACH, rent, regular till cash at the home branch and the odd supplier wire.
#: Takings exceed costs by about $3,000 a month on average (a modest margin): with no
#: drift, a year of ordinary months overdrew about 1 business account in 120.
DEFAULT_SMALL_BUSINESS_RULES: tuple[Rule, ...] = (
    Payments(name="card_settlements", code="ACH_CREDIT", count=8, amount=LogNormal(median=2_200, sigma=0.4)),
    Payments(name="supplier_payments", code="ACH_DEBIT", count=4, amount=LogNormal(median=1_500, sigma=0.5)),
    Payments(name="staff_payroll", code="ACH_DEBIT", count=2, amount=Normal(3_500, 400, low=2_000)),
    Rent(amount=Normal(3_000, 500, low=1_500, high=4_500)),
    CardSpend(count=Poisson(10), amount=LogNormal(median=60, sigma=0.8)),
    Payments(name="cash_deposits", code="CASH_DEPOSIT", count=3, amount=Uniform(400, 2_500)),
    Payments(name="supplier_wires", code="WIRE_OUT", count=1, amount=Uniform(1_000, 4_000),
             counterparty_country="US"),
)


# --------------------------------------------------------------- profile-driven rules
# Used by ``segments.activity.rules_for``: every stable fact comes from the customer's true
# profile (passed in as fields); only month-to-month variation is drawn here. The default
# rules above are untouched, so worlds built from them are unchanged.

#: Revenue multiplier per seasonality pattern, by calendar month.
SEASON_FACTORS: dict[str, dict[int, float]] = {
    "summer_peak": {6: 1.3, 7: 1.3, 8: 1.3},
    "winter_peak": {12: 1.3, 1: 1.3, 2: 1.3},
    "year_end_peak": {11: 1.4, 12: 1.4},
    "autumn_peak": {9: 1.3, 10: 1.3, 11: 1.3},
}
#: Month-to-month variation of a monthly total around its profile value.
MONTHLY_VARIATION = Normal(1.0, 0.05, low=0.85, high=1.15)
#: Share of a daily or per-transaction cap a split deposit aims for, leaving room for the jitter.
CAP_HEADROOM = 0.7


def season_factor(seasonality: str, month: int) -> float:
    return SEASON_FACTORS.get(seasonality, {}).get(month, 1.0)


def _last_weekday_on_or_before(day: date) -> date:
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _weekday_in_month(day: date, end: date) -> date:
    """``day`` rolled forward to a weekday, or back if that leaves the month."""
    forward = _weekday_on_or_after(day)
    return forward if forward <= end else _last_weekday_on_or_before(day)


def _spread(ctx: RuleContext, days: list[date], n: int) -> list[date]:
    """``n`` distinct days evenly spread over ``days`` (n <= len(days)), with a drawn offset."""
    offset = ctx.draw("offset", Uniform(0, 1))
    return [days[min(int((i + offset) * len(days) / n), len(days) - 1)] for i in range(n)]


@dataclass(frozen=True)
class Receipts:
    """One channel of a customer's monthly takings (cash, card settlements or checks).

    ``monthly_amount`` is the profile's figure for this channel (revenue × its share), scaled
    by the month's seasonality factor and a small monthly variation, then split over distinct
    days. Deposits are split finely enough to stay under the institution's daily and
    per-transaction caps where the month has days enough; when it doesn't, the cap drops them
    and ``segments.verify`` reports the shortfall.
    """

    name: str
    code: str
    monthly_amount: float
    typical: float = 2_500.0
    seasonality: str = "none"
    min_count: int = 1

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        if self.monthly_amount <= 0:
            return []
        spec = CODES[self.code]
        at_branch = spec.channel in BRANCH_CHANNELS
        days = ctx.business_days() if at_branch else [d for d in ctx.days() if d.weekday() < 5]
        if not days:
            return []
        total = (self.monthly_amount * season_factor(self.seasonality, ctx.start.month)
                 * ctx.draw("variation", MONTHLY_VARIATION))
        n = max(self.min_count, math.ceil(total / self.typical))
        limit = ctx.world.institution.limit(self.code, ctx.customer.type)
        caps = [c for c in (limit.daily, limit.per_transaction) if c is not None]
        if caps:
            n = max(n, math.ceil(total / (CAP_HEADROOM * float(min(caps)))))
        n = min(n, len(days))
        weights = [ctx.draw(f"r{i}/weight", Uniform(0.85, 1.15)) for i in range(n)]
        scale = total / sum(weights)
        postings = []
        for i, day in enumerate(_spread(ctx, days, n)):
            details: dict[str, Any] = {}
            if at_branch:
                ts = ctx.teller_time(f"r{i}/time", day, 9, 17)
            else:
                ts = ctx.time_on(f"r{i}/time", day, 6, 18)
                details["counterparty_name"] = ctx.stable_fake("payer").company() \
                    if self.code == "ACH_CREDIT" else ctx.fake(f"r{i}/payer").name()
                details["counterparty_country"] = "US"
            postings.append(ctx.post(f"r{i}", ctx.account, "credit", self.code, weights[i] * scale, ts, **details))
        return postings


@dataclass(frozen=True)
class SupplierPayments:
    """Monthly payments to a fixed set of regular suppliers, each paid once a month.

    Suppliers ``first`` .. ``first + suppliers - 1`` of the customer: their names, countries,
    pay days and shares of the monthly amount are stable draws, so the same suppliers recur
    every month. Domestic (ACH) and foreign (wire) suppliers number from one list, so the
    customer's supplier count is the profile's ``regular_suppliers``.
    """

    suppliers: int
    monthly_amount: float
    code: str = "ACH_DEBIT"
    countries: tuple[str, ...] = ("US",)
    first: int = 0
    name: str = "supplier_payments"

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        if self.suppliers <= 0 or self.monthly_amount <= 0:
            return []
        indices = range(self.first, self.first + self.suppliers)
        weights = {i: ctx.stable_draw(f"s{i}/weight", Uniform(0.5, 1.5)) for i in indices}
        scale = self.monthly_amount / sum(weights.values())
        postings = []
        for i in indices:
            name = ctx.world.draws.fake(f"{ctx.customer.handle}/supplier/{i}/name").company()
            country = self.countries[min(int(ctx.stable_draw(f"s{i}/country", Uniform(0, 1)) * len(self.countries)),
                                         len(self.countries) - 1)]
            pay_day = ctx.stable_draw(f"s{i}/day", IntRange(1, 28))
            day = _weekday_in_month(ctx.start.replace(day=pay_day), ctx.end)
            amount = weights[i] * scale * ctx.draw(f"s{i}/variation", MONTHLY_VARIATION)
            postings.append(ctx.post(
                f"s{i}", ctx.account, "debit", self.code, amount, ctx.time_on(f"s{i}/time", day, 9, 16),
                counterparty_name=name, counterparty_country=country,
            ))
        return postings


@dataclass(frozen=True)
class StaffPayroll:
    """A business's payroll: two ACH debits a month (mid-month and the last weekday) to one
    payroll provider, marked ``PAYROLL`` in the memo as payroll debits are."""

    monthly_amount: float
    name: str = "staff_payroll"

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        if self.monthly_amount <= 0:
            return []
        provider = ctx.stable_fake("provider").company()
        days = (_weekday_in_month(ctx.start.replace(day=15), ctx.end),
                _last_weekday_on_or_before(ctx.end))
        return [
            ctx.post(f"run{i}", ctx.account, "debit", "ACH_DEBIT",
                     self.monthly_amount / 2 * ctx.draw(f"run{i}/variation", Normal(1.0, 0.02, low=0.95, high=1.05)),
                     datetime.combine(day, time(5, 0)), counterparty_name=provider,
                     counterparty_country="US", memo="PAYROLL")
            for i, day in enumerate(days)
        ]


@dataclass(frozen=True)
class ForeignWires:
    """An individual's occasional wires to and from family or contacts abroad.

    About ``per_year`` wires a year (a Poisson count each month); each is outgoing with
    probability ``out_share``, of about ``amount``, to a stable contact in one of ``countries``.
    """

    per_year: float
    amount: float
    countries: tuple[str, ...]
    out_share: float = 0.5
    name: str = "foreign_wires"

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        if self.per_year <= 0 or self.amount <= 0 or not self.countries:
            return []
        days = [d for d in ctx.days() if d.weekday() < 5]
        if not days:
            return []
        postings = []
        for i in range(ctx.draw("count", Poisson(self.per_year / 12))):
            outgoing = ctx.draw(f"w{i}/direction", Uniform(0, 1)) < self.out_share
            contact = ctx.pick(f"w{i}/contact", list(range(min(3, len(self.countries)))))
            country = self.countries[contact]
            postings.append(ctx.post(
                f"w{i}", ctx.account, "debit" if outgoing else "credit", "WIRE_OUT" if outgoing else "WIRE_IN",
                self.amount * ctx.draw(f"w{i}/size", Uniform(0.8, 1.2)),
                ctx.time_on(f"w{i}/time", ctx.pick(f"w{i}/day", days), 9, 16),
                counterparty_name=ctx.world.draws.fake(f"{ctx.stable_scope}/contact/{contact}").name(),
                counterparty_country=country,
            ))
        return postings
