"""Hand-written parameterized positive for rf_funnel_account (test fixture).

Each deposit is made in one out-of-area state, so ``n_states`` above ``n_deposits``
cannot be built: the realized state count is ``min(n_states, n_deposits)``.
"""

from datetime import date, datetime, time, timedelta

from redflag_sim.world import Fixed, Uniform, World
from redflag_sim.world.rules import CashDeposits, Payments

EXPECTED = "fire"
BREAKS = None
DESCRIPTION = "Out-of-area cash deposits into a New York account, most of it moved out soon after."
SEED = 41729

DEFAULT_SETTINGS = {
    "n_deposits": 6,
    "n_states": 2,
    "deposit_amount": None,
    "window_days": 13,
    "outflow_channel": "WIRE_OUT",
    "outflow_ratio": 0.9,
    "outflow_delay_days": 2,
}
OUT_OF_AREA = ("TX", "CA", "IL", "FL", "GA", "AZ", "PA")


def _business_day(day):
    return day + timedelta(days=1) if day.weekday() == 6 else day


class DepositsAndOutflows:
    name = "regional_cash_and_outflows"

    def __init__(self, s):
        self.s = s

    def propose(self, ctx):
        s = self.s
        n, span = s["n_deposits"], s["window_days"]
        states = OUT_OF_AREA[: s["n_states"]]
        offsets = [0] if n == 1 else [round(i * (span - 1) / (n - 1)) for i in range(n)]
        postings, amounts = [], []
        last_day = ctx.start
        for i, offset in enumerate(offsets):
            day = ctx.start + timedelta(days=offset)
            if day.weekday() == 6:
                day += timedelta(days=-1 if 0 < offset < span - 1 else 1)
            last_day = max(last_day, day)
            amount = s["deposit_amount"] or ctx.draw(f"amount_{i}", Uniform(2000, 9000))
            amounts.append(round(amount, 2))
            branch = ctx.pick(f"branch_{i}", ctx.world.branches_in(states[i % len(states)]))
            postings.append(ctx.post(
                f"deposit_{i}", ctx.account, "credit", "CASH_DEPOSIT", amount,
                datetime.combine(day, time(10, 0)), branch_id=branch.branch_id,
            ))
        total_out = round(sum(amounts) * s["outflow_ratio"], 2)
        out_day = _business_day(last_day + timedelta(days=s["outflow_delay_days"]))
        code = s["outflow_channel"]
        details = {}
        if code in ("WIRE_OUT", "P2P_OUT"):
            details = {"counterparty_name": "Harbor Property Services", "counterparty_country": "US"}
        postings.append(ctx.post("outflow", ctx.account, "debit", code, total_out,
                                 datetime.combine(out_day, time(12, 0)), **details))
        return postings


def build(settings=None):
    s = {**DEFAULT_SETTINGS, **(settings or {})}
    world = World(seed=SEED)
    customer = world.add_customer(occupation="accountant", onboarded="2022-03-01", name="Morgan Ellis",
                                  expected_monthly_volume=9000)
    account = world.open_account(customer, opened="2022-03-07", opening_balance=50000,
                                 branch_id=world.branches_in("NY")[0].branch_id)
    rules = (
        Payments(name="salary", code="PAYROLL", count=1, amount=Fixed(6000)),
        Payments(name="rent", code="BILL_PAY", count=1, amount=Fixed(1600)),
        CashDeposits(count=1, amount=Uniform(100, 200), branch_states=("NY",), name="cash_deposits"),
    )
    world.apply_normal_model(customer, start="2024-09-01", end="2025-06-30", rules=rules)
    start = date(2025, 2, 3)
    end = start + timedelta(days=s["window_days"] + s["outflow_delay_days"] + 3)
    world.intervene(customer, window=(start.isoformat(), end.isoformat()), account=account,
                    rule=DepositsAndOutflows(s), replace="cash_deposits", evidence="rf_funnel_account",
                    name="regional_cash_and_outflows", settings=s)
    return world
