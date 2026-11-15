"""Fixture episode: one customer structures cash in March 2025 (single-flag slot).

Tests flip the knobs below (by text replacement) to plant one failure at a time.
"""

from datetime import date, datetime, time, timedelta

from redflag_sim.world import Fixed, Uniform, World
from redflag_sim.world.rules import CashDeposits, Payments

SEED = 3333
BRANCH_SEED = 2222

# Knobs.
SPLIT = False          # deposits alternate between two customers
PARTIAL_TAG = False    # also tag an ordinary card purchase in the window
HISTORY_BURST = False  # an untagged structuring burst in the prior history
FUNNEL_NOISE = False   # an untagged funnel-account pattern in the prior history
BIG_AFTER = False      # an untagged $10,500 cash deposit the day after the window
DEPOSITS = [(0, "11:00"), (1, "11:00"), (2, "11:00"), (3, "11:00")]  # (day offset, time)

WINDOW = (date(2025, 3, 3), date(2025, 3, 9))
SETTINGS = {"n_deposits": 4, "window_days": 4, "deposit_amount": 9000, "n_accounts": 2, "n_branches": 2}

RULES = (
    Payments(name="salary", code="PAYROLL", count=2, amount=Fixed(3000)),
    Payments(name="rent", code="BILL_PAY", count=1, amount=Fixed(1600)),
    Payments(name="card_spend", code="CARD_PURCHASE", count=8, amount=Fixed(40)),
    CashDeposits(count=1, amount=Uniform(100, 200), branch_states=("NY",), name="cash_deposits"),
)


def _at(day, hhmm):
    hours, minutes = hhmm.split(":")
    return datetime.combine(day, time(int(hours), int(minutes)))


class Deposits:
    name = "split_cash"

    def __init__(self, accounts):
        self.accounts = accounts

    def propose(self, ctx):
        branches = ctx.world.branches_in("NY")
        out = []
        for i, (offset, hhmm) in enumerate(DEPOSITS):
            day = ctx.start + timedelta(days=offset)
            out.append(ctx.post(f"dep{i}", self.accounts[i % len(self.accounts)], "credit", "CASH_DEPOSIT",
                                SETTINGS["deposit_amount"], _at(day, hhmm), branch_id=branches[i % 2].branch_id))
        return out


def _customer(world, occupation):
    customer = world.add_customer(occupation=occupation, onboarded="2023-01-09", expected_monthly_volume=6000)
    home = world.branches_in("NY")[0].branch_id
    for opened in ("2023-01-10", "2023-02-14"):
        world.open_account(customer, opened=opened, opening_balance=30000, branch_id=home)
    world.apply_normal_model(customer, start="2024-07-01", end="2025-06-30", rules=RULES)
    return customer


def build(settings=None):
    world = World(seed=SEED, branch_seed=BRANCH_SEED)
    main = _customer(world, "pharmacist")
    accounts = world.accounts_of(main)
    if SPLIT:
        other = _customer(world, "electrician")
        accounts = [accounts[0], world.accounts_of(other)[0]]
        world.intervene(other, window=WINDOW, rule=Payments(name="quiet", code="CARD_PURCHASE", count=1),
                        replace="cash_deposits", evidence=False, name="other_quiet")
    world.intervene(main, window=WINDOW, rule=Deposits(accounts), replace="cash_deposits",
                    evidence="rf_cash_structuring", name="split_cash", settings=SETTINGS)
    a0 = world.accounts_of(main)[0]
    ny = world.branches_in("NY")[0].branch_id
    if PARTIAL_TAG:
        world.post(a0, "debit", "CARD_PURCHASE", 25, "2025-03-04 13:00:00", counterparty_name="Corner Deli",
                   evidence="rf_cash_structuring")
    if HISTORY_BURST:
        for i, day in enumerate(("2024-10-07", "2024-10-08", "2024-10-09")):
            world.post(a0, "credit", "CASH_DEPOSIT", 9100 + i, f"{day} 11:00:00", branch_id=ny)
    if FUNNEL_NOISE:
        for i, (day, state) in enumerate((("2024-11-04", "TX"), ("2024-11-06", "CA"), ("2024-11-08", "TX"),
                                          ("2024-11-11", "CA"))):
            world.post(a0, "credit", "CASH_DEPOSIT", 3000, f"{day} 10:00:00",
                       branch_id=world.branches_in(state)[0].branch_id, key=f"noise/{i}")
        world.post(a0, "debit", "WIRE_OUT", 10800, "2024-11-13 12:00:00",
                   counterparty_name="Lakeside Imports", counterparty_country="US")
    if BIG_AFTER:
        world.post(a0, "credit", "CASH_DEPOSIT", 10500, "2025-03-10 08:30:00", branch_id=ny)
    return world
