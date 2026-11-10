from datetime import date, timedelta

from redflag_sim.world import Uniform, World
from redflag_sim.world.rules import DEFAULT_RETAIL_RULES, RuleContext

EXPECTED = "silent"
BREAKS = "c4"
DESCRIPTION = "Four near-threshold cash deposits are spaced a week apart, so no five-day window contains even two."
SEED = 732019

# Only these intervention settings differ between examples.
CODE = "CASH_DEPOSIT"
COUNT = 4
AMOUNT_LOW, AMOUNT_HIGH = 8800, 9400
SPACING_DAYS = 7


class DepositBurst:
    name = "scheduled_deposits"

    def propose(self, ctx: RuleContext):
        branches = ctx.world.branches_in("TX")[:2]
        assert len(branches) == 2
        assert len(ctx.accounts) == 2
        postings = []
        for i in range(COUNT):
            day = ctx.start + timedelta(days=i * SPACING_DAYS)
            assert day <= ctx.end and day.weekday() < 6
            amount = ctx.draw(f"amount_{i}", Uniform(AMOUNT_LOW, AMOUNT_HIGH))
            ts = ctx.time_on(f"time_{i}", day, 10, 15)
            details = {}
            if CODE == "CASH_DEPOSIT":
                details["branch_id"] = branches[i % 2].branch_id
            postings.append(ctx.post(
                f"deposit_{i}", ctx.accounts[i % 2], "credit", CODE,
                amount, ts, **details
            ))
        return postings


def build() -> World:
    world = World(seed=SEED)
    customer = world.add_customer(
        occupation="school teacher", onboarded="2023-01-09",
        type="individual", name="Morgan Ellis", country="US",
        expected_monthly_volume=4500, segment="retail"
    )
    home = world.branches_in("TX")[0].branch_id
    for opened in ("2023-01-10", "2023-06-12"):
        world.open_account(
            customer, opened=opened, opening_balance=30000,
            product="checking", branch_id=home
        )
    world.apply_normal_model(
        customer, start="2025-01-01", end="2025-06-30",
        rules=DEFAULT_RETAIL_RULES
    )
    start = date(2025, 3, 10)  # Monday; daily or weekly deposits avoid Sunday.
    end = start + timedelta(days=(COUNT - 1) * SPACING_DAYS)
    world.intervene(
        customer, window=(start.isoformat(), end.isoformat()),
        rule=DepositBurst(), replace="cash_deposits",
        evidence="rf_cash_structuring", name="scheduled_deposits"
    )
    # c1 cash, c2 near-threshold amounts, and c3 four qualifying deposits hold.
    # The same owner is retained, but c4 fails on time: 21 days total span.
    # Every adjacent pair is >6 days apart, excluding qualifying sub-bursts.
    return world
