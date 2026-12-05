"""Hand-written test fixture (not model output): the shape of a card's positive example.

One customer with explicit ``rules=``, and an intervention that replaces ``cash_deposits``.
The segment-check tests build it in-process to exercise ``use_normal_override``.
"""

from datetime import date, timedelta

from redflag_sim.world import Fixed, World
from redflag_sim.world.rules import DEFAULT_RETAIL_RULES, RuleContext

SEED = 4242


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
    customer = world.add_customer(occupation="teacher", onboarded="2023-01-09")
    world.open_account(customer, opened="2023-01-10", opening_balance=20_000)
    world.apply_normal_model(customer, start="2025-01-01", end="2025-06-30", rules=DEFAULT_RETAIL_RULES)
    start = date(2025, 3, 10)
    world.intervene(customer, window=(start.isoformat(), (start + timedelta(days=2)).isoformat()),
                    rule=ThreeDeposits(), replace="cash_deposits", evidence="rf_fixture", name="three_deposits")
    return world
