from datetime import timedelta
from redflag_sim.world import World, Fixed, Uniform
from redflag_sim.world.rules import CashDeposits, Payments

EXPECTED = "silent"
BREAKS = "c4"
DESCRIPTION = "Six out-of-area cash deposits span two states and 12 days, but no intervention outflow occurs and ordinary spending is far below 80%."
SEED = 41729


class DepositAndWire:
    name = "regional_cash_and_wires"

    def __init__(self, states, slots, outflow_ratio):
        self.states = states
        self.slots = slots
        self.outflow_ratio = outflow_ratio

    def propose(self, ctx):
        postings = []
        offsets = (0, 2, 4, 7, 9, 12)
        for i in self.slots:
            day = ctx.start + timedelta(days=offsets[i])
            amount = ctx.draw(f"amount_{i}", Uniform(8000, 9900))
            state = self.states[i % len(self.states)]
            branch = ctx.pick(f"branch_{i}", ctx.world.branches_in(state))
            postings.append(ctx.post(
                f"deposit_{i}", ctx.account, "credit", "CASH_DEPOSIT", amount,
                ctx.time_on(f"deposit_time_{i}", day, 9, 10),
                branch_id=branch.branch_id,
            ))
            if self.outflow_ratio:
                postings.append(ctx.post(
                    f"wire_{i}", ctx.account, "debit", "WIRE_OUT",
                    amount * self.outflow_ratio,
                    ctx.time_on(f"wire_time_{i}", day + timedelta(days=2), 11, 12),
                    counterparty_name="Harbor Property Services",
                    counterparty_country="US",
                ))
        return postings


def build() -> World:
    world = World(seed=SEED)
    customer = world.add_customer(
        occupation="accountant", onboarded="2022-03-01", type="individual",
        name="Morgan Ellis", expected_monthly_volume=9000,
    )
    account = world.open_account(
        customer, opened="2022-03-07", opening_balance=50000,
        branch_id=world.branches_in("NY")[0].branch_id,
    )
    # Identical, bounded everyday activity in every example. Normal cash stays
    # in the home state, so it cannot create an out-of-area series elsewhere.
    rules = (
        Payments(name="salary", code="PAYROLL", count=1, amount=Fixed(6000)),
        Payments(name="rent", code="BILL_PAY", count=1, amount=Fixed(1600)),
        Payments(name="card_spend", code="CARD_PURCHASE", count=24, amount=Fixed(35)),
        CashDeposits(count=1, amount=Uniform(100, 200), branch_states=("NY",), name="cash_deposits"),
    )
    world.apply_normal_model(customer, start="2024-09-01", end="2025-04-30", rules=rules)
    world.intervene(
        customer, window=("2025-02-03", "2025-02-24"), account=account,
        rule=DepositAndWire(states=("TX", "CA"), slots=(0, 1, 2, 3, 4, 5), outflow_ratio=0.0),
        replace="cash_deposits", evidence="rf_funnel_account",
        name="regional_cash_and_wires",
    )
    # c1: NY differs from TX/CA. c2: two out-of-area states.
    # c3: six deposits span 12 days. c4 alone fails: no intervention debits.
    # The entire relevant interval is in February. All February normal debits
    # total at most 1600 + 24*35 = 2440, versus >= 48000 in deposits;
    # 2440/48000 < 0.051, comfortably below the required 80%.
    return world
