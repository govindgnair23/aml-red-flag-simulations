"""Fixture episode for a slot with profiles: slot profile 0 structures cash in the flag's window.

The fixture author fills in the constants from ``slot.json`` (by text replacement), so the
script builds whatever structuring settings the allocator drew. Tests flip the knobs below
to plant one failure at a time.
"""

from datetime import date, datetime, time, timedelta

from redflag_sim.world import World

SEED = 3333
BRANCH_SEED = 2222
HISTORY = ("2024-07-01", "2025-06-30")
WINDOW = (date(2025, 3, 3), date(2025, 3, 9))
SETTINGS = {"n_deposits": 4, "window_days": 4, "deposit_amount": 9000, "n_accounts": 1, "n_branches": 2}

# Knobs.
NO_PROFILE = False     # a second bank customer made with add_customer, not from a slot profile
CHANGE_NORMAL = False  # extra ordinary card purchases on the profiled customer every month
REUSE = False          # slot profile 0 used for a second customer
REDECLARE = False      # the profiled customer's declared occupation and volume overwritten
LEAK_PROFILE = False   # a memo quoting the slot profile's private profile_id
LEAK_LABEL = False     # a memo naming the red flag in plain words
EARLY_END = False      # the profiled customer's ordinary activity stops two months before the period ends


def _days(n, span):
    """``n`` deposit days spanning exactly ``span`` calendar days, never on a Sunday."""
    first = WINDOW[0]
    while first.weekday() == 6 or (first + timedelta(days=span - 1)).weekday() == 6:
        first += timedelta(days=1)
    last = first + timedelta(days=span - 1)
    assert last <= WINDOW[1], "the window is too short for this span"
    days = []
    for i in range(n):
        day = first + timedelta(days=round(i * (span - 1) / (n - 1))) if n > 1 else first
        if day.weekday() == 6:
            day -= timedelta(days=1)
        days.append(day)
    return days


class Deposits:
    name = "split_cash"

    def __init__(self, accounts, branches):
        self.accounts = accounts
        self.branches = branches

    def propose(self, ctx):
        out = []
        for i, day in enumerate(_days(SETTINGS["n_deposits"], SETTINGS["window_days"])):
            ts = ctx.teller_time(f"t{i}", day, 9, 17)
            out.append(ctx.post(f"dep{i}", self.accounts[i % len(self.accounts)], "credit", "CASH_DEPOSIT",
                                SETTINGS["deposit_amount"], ts,
                                branch_id=self.branches[i % len(self.branches)].branch_id))
        return out


def build(settings=None):
    world = World(seed=SEED, branch_seed=BRANCH_SEED)
    end = date.fromisoformat(HISTORY[1]) - timedelta(days=61) if EARLY_END else HISTORY[1]
    customer = world.add_profiled_customer(0, history_start=HISTORY[0], end=end)
    product = "business_checking" if customer.type == "business" else "checking"
    accounts = world.accounts_of(customer)
    for _ in range(SETTINGS["n_accounts"] - 1):
        accounts.append(world.open_account(customer, opened=HISTORY[0], product=product))
    home = world.branch(accounts[0].branch_id)
    branches = sorted(world.branches, key=lambda b: (b.state != home.state, b.branch_id != home.branch_id))
    branches = branches[:min(SETTINGS["n_branches"], SETTINGS["n_deposits"])]
    world.intervene(customer, window=WINDOW, rule=Deposits(accounts, branches), replace="cash_deposits",
                    evidence="rf_cash_structuring", name="split_cash", settings=SETTINGS)
    if NO_PROFILE:
        other = world.add_customer(occupation="electrician", onboarded="2023-01-09")
        world.open_account(other, opened="2023-01-10", opening_balance=5000)
        world.apply_normal_model(other, start=HISTORY[0], end=HISTORY[1])
    if CHANGE_NORMAL:
        month = date.fromisoformat(HISTORY[0])
        while month < date.fromisoformat(HISTORY[1]):
            for i in range(40):
                ts = datetime.combine(month + timedelta(days=i % 27), time(10 + i % 8, (7 * i + 3) % 60))
                world.post(accounts[0], "debit", "CARD_PURCHASE", 3 + i % 4, ts, counterparty_name="Corner Deli")
            month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    if LEAK_PROFILE or LEAK_LABEL:
        note = (f"ref {world.true_profiles[customer.customer_id].profile_id}" if LEAK_PROFILE
                else "Cash Structuring run")
        world.post(accounts[0], "debit", "CARD_PURCHASE", 14, datetime.combine(WINDOW[0], time(13, 5)),
                   counterparty_name="Corner Deli", memo=note)
    if REUSE:
        world.add_profiled_customer(0, history_start=HISTORY[0], end=HISTORY[1])
    if REDECLARE:
        object.__setattr__(customer, "occupation_or_industry", "pilot")
        object.__setattr__(customer, "expected_monthly_volume", 999_000)
    return world
