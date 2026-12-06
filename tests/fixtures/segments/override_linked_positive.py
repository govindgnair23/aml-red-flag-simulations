"""Hand-written test fixture (not model output): a linked positive whose evidence owner comes second.

A clean counterparty is created and given its normal model first; the planted customer
(who owns the evidence account) is created second. The segment check must replay the
override on the planted customer, not on the first customer given a normal model.
"""

from datetime import date, timedelta

from redflag_sim.world import Fixed, World
from redflag_sim.world.rules import DEFAULT_RETAIL_RULES, RuleContext

SEED = 4243


class ThreeDeposits:
    name = "three_deposits"

    def propose(self, ctx: RuleContext):
        return [
            ctx.post(f"deposit_{i}", ctx.account, "credit", "CASH_DEPOSIT",
                     ctx.draw(f"amount_{i}", Fixed(9000)),
                     ctx.time_on(f"time_{i}", ctx.start + timedelta(days=i), 10, 14))
            for i in range(3)
        ]


def build() -> World:
    world = World(seed=SEED)
    counterparty = world.add_customer(occupation="nurse", onboarded="2023-01-05")
    world.open_account(counterparty, opened="2023-01-06", opening_balance=8_000)
    world.apply_normal_model(counterparty, start="2025-01-01", end="2025-06-30", rules=DEFAULT_RETAIL_RULES)
    planted = world.add_customer(occupation="teacher", onboarded="2023-01-09")
    world.open_account(planted, opened="2023-01-10", opening_balance=20_000)
    world.apply_normal_model(planted, start="2025-01-01", end="2025-06-30", rules=DEFAULT_RETAIL_RULES)
    start = date(2025, 3, 10)
    world.intervene(planted, window=(start.isoformat(), (start + timedelta(days=2)).isoformat()),
                    rule=ThreeDeposits(), replace="cash_deposits", evidence="rf_fixture", name="three_deposits")
    return world
