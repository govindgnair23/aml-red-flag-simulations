"""Hand-written parameterized positive for rf_funnel_account (test fixture).

Out-of-area cash deposits (TX, CA) into a NY account, each followed two days later by a
wire of ``outflow_ratio`` times the deposit. Ordinary rent (bill pay) and card spend keep
running inside the window: they are the debits an unscoped detector over-counts.
"""

from datetime import timedelta

from redflag_sim.world import Fixed, Uniform, World
from redflag_sim.world.rules import CashDeposits, Payments

EXPECTED = "fire"
BREAKS = None
DESCRIPTION = "Cash deposits in Texas and California enter a New York account over 12 days, and most leaves by wire."
SEED = 41729

DEFAULT_SETTINGS = {
    "n_deposits": 6,
    "n_states": 2,
    "deposit_amount": None,
    "window_days": None,
    "outflow_channel": "WIRE_OUT",
    "outflow_ratio": 0.9,
    "outflow_delay_days": None,
}
STATES = ("TX", "CA", "FL", "IL", "WA")


class DepositAndWire:
    name = "regional_cash_and_wires"

    def __init__(self, s):
        self.s = s

    def propose(self, ctx):
        s = self.s
        n = s["n_deposits"]
        offsets = [0] if n == 1 else [round(i * 12 / (n - 1)) for i in range(n)]
        postings = []
        for i, offset in enumerate(offsets):
            day = ctx.start + timedelta(days=offset)
            if day.weekday() == 6:  # branches are closed on Sunday
                day += timedelta(days=1)
            amount = ctx.draw(f"amount_{i}", Uniform(8000, 9900))
            state = STATES[i % s["n_states"]]
            branch = ctx.pick(f"branch_{i}", ctx.world.branches_in(state))
            postings.append(ctx.post(
                f"deposit_{i}", ctx.account, "credit", "CASH_DEPOSIT", amount,
                ctx.time_on(f"deposit_time_{i}", day, 9, 10), branch_id=branch.branch_id,
            ))
            postings.append(ctx.post(
                f"wire_{i}", ctx.account, "debit", s["outflow_channel"], amount * s["outflow_ratio"],
                ctx.time_on(f"wire_time_{i}", day + timedelta(days=2), 11, 12),
                counterparty_name="Harbor Property Services", counterparty_country="US",
            ))
        return postings


def build(settings=None):
    s = {**DEFAULT_SETTINGS, **(settings or {})}
    world = World(seed=SEED)
    customer = world.add_customer(
        occupation="accountant", onboarded="2022-03-01", type="individual",
        name="Morgan Ellis", expected_monthly_volume=9000,
    )
    account = world.open_account(
        customer, opened="2022-03-07", opening_balance=50000,
        branch_id=world.branches_in("NY")[0].branch_id,
    )
    rules = (
        Payments(name="salary", code="PAYROLL", count=1, amount=Fixed(6000)),
        Payments(name="rent", code="BILL_PAY", count=1, amount=Fixed(1600)),
        Payments(name="card_spend", code="CARD_PURCHASE", count=24, amount=Fixed(35)),
        CashDeposits(count=1, amount=Uniform(100, 200), branch_states=("NY",), name="cash_deposits"),
    )
    world.apply_normal_model(customer, start="2024-09-01", end="2025-04-30", rules=rules)
    world.intervene(
        customer, window=("2025-02-03", "2025-02-24"), account=account, rule=DepositAndWire(s),
        replace="cash_deposits", evidence="rf_funnel_account", name="regional_cash_and_wires", settings=s,
    )
    return world
