"""Hand-written parameterized positive for rf_cash_structuring (test fixture)."""

from datetime import date, datetime, time, timedelta

from redflag_sim.world import Uniform, World
from redflag_sim.world.rules import DEFAULT_RETAIL_RULES

EXPECTED = "fire"
BREAKS = None
DESCRIPTION = "Cash deposits just under $10,000 split across accounts and branches within a few days."
SEED = 732019

DEFAULT_SETTINGS = {
    "n_deposits": 4,
    "window_days": 4,
    "deposit_amount": None,  # None: each amount drawn from 8,800-9,400
    "n_accounts": 2,
    "n_branches": 2,
    "window_days_start_time": None,
    "window_days_end_time": None,
}
MAX_ACCOUNTS = 3


def _hm(text, default):
    if text is None:
        return default
    hours, minutes = text.split(":")
    return time(int(hours), int(minutes))


class DepositBurst:
    name = "deposit_burst"

    def __init__(self, s):
        self.s = s

    def propose(self, ctx):
        s = self.s
        n, span = s["n_deposits"], s["window_days"]
        branches = ctx.world.branches[: s["n_branches"]]
        accounts = list(ctx.accounts)[: s["n_accounts"]]
        offsets = [0] if n == 1 else [round(i * (span - 1) / (n - 1)) for i in range(n)]
        postings = []
        for i, offset in enumerate(offsets):
            day = ctx.start + timedelta(days=offset)
            if day.weekday() == 6:  # branches are closed on Sunday
                day += timedelta(days=-1 if 0 < offset < span - 1 else 1)
            if s["deposit_amount"] is None:
                amount = ctx.draw(f"amount_{i}", Uniform(8800, 9400))
            else:
                amount = s["deposit_amount"]
            if i == 0 and s["window_days_start_time"]:
                ts = datetime.combine(day, _hm(s["window_days_start_time"], time(10)))
            elif i == n - 1 and s["window_days_end_time"]:
                ts = datetime.combine(day, _hm(s["window_days_end_time"], time(10)))
            else:
                ts = ctx.time_on(f"time_{i}", day, 10, 15)
            postings.append(ctx.post(
                f"deposit_{i}", accounts[i % len(accounts)], "credit", "CASH_DEPOSIT", amount, ts,
                branch_id=branches[i % len(branches)].branch_id,
            ))
        return postings


def build(settings=None):
    s = {**DEFAULT_SETTINGS, **(settings or {})}
    world = World(seed=SEED)
    customer = world.add_customer(
        occupation="school teacher", onboarded="2023-01-09", name="Morgan Ellis",
        expected_monthly_volume=4500,
    )
    home = world.branches_in("TX")[0].branch_id
    for k in range(MAX_ACCOUNTS):
        world.open_account(customer, opened=f"2023-0{k + 1}-12", opening_balance=30000, branch_id=home)
    world.apply_normal_model(customer, start="2025-01-01", end="2025-06-30", rules=DEFAULT_RETAIL_RULES)
    start = date(2025, 3, 10)  # a Monday
    end = start + timedelta(days=s["window_days"] - 1)
    if end.weekday() == 6:
        start, end = start + timedelta(days=1), end + timedelta(days=1)
    world.intervene(
        customer, window=(start.isoformat(), end.isoformat()), rule=DepositBurst(s),
        replace="cash_deposits", evidence="rf_cash_structuring", name="deposit_burst", settings=s,
    )
    return world
