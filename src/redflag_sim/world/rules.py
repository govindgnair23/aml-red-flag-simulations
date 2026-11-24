"""Normal-model rules: named generators of everyday postings.

A rule proposes postings for one period (a calendar month for the normal model,
the window for an intervention). It draws every random value through its
``RuleContext``, whose scope is ``<customer>/<period>/<rule>``, so rules never
share randomness and a change to one rule leaves the others untouched.
"""

from __future__ import annotations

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


@dataclass(frozen=True)
class CardSpend:
    """Everyday card purchases between 08:00 and 22:00."""

    count: Distribution = Poisson(18)
    amount: Distribution = LogNormal(median=32, sigma=0.8)
    name: str = "card_spend"

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        days = ctx.days()
        postings = []
        for i in range(ctx.draw("count", self.count)):
            day = ctx.pick(f"p{i}/day", days)
            postings.append(
                ctx.post(
                    f"p{i}", ctx.account, "debit", "CARD_PURCHASE",
                    max(ctx.draw(f"p{i}/amount", self.amount), 1.0),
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

    def propose(self, ctx: RuleContext) -> list[Transaction]:
        spec = CODES[self.code]
        at_branch = spec.channel in BRANCH_CHANNELS
        days = ctx.business_days() if at_branch else ctx.days()
        if not days:
            return []
        when = ctx.teller_time if at_branch else ctx.time_on
        postings = []
        for i in range(self.count):
            details: dict[str, Any] = {}
            if not at_branch:
                details = {
                    "counterparty_name": ctx.fake(f"p{i}/party").company(),
                    "counterparty_country": self.counterparty_country,
                }
            postings.append(
                ctx.post(
                    f"p{i}", ctx.account, spec.direction, self.code,
                    ctx.draw(f"p{i}/amount", self.amount),
                    when(f"p{i}/time", ctx.pick(f"p{i}/day", days), 9, 17),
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
