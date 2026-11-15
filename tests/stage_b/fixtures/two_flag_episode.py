"""Fixture episode: structuring, then a funnel account, on one customer (sequential).

Tests flip the knobs below (by text replacement) to plant one violation at a time.
"""

from datetime import date, datetime, time, timedelta

from redflag_sim.world import Fixed, Uniform, World
from redflag_sim.world.rules import CashDeposits, Payments

SEED = 1111
BRANCH_SEED = 2222

# Knobs.
EXTRA_CASH = False          # an untagged cash deposit inside the structuring window
SPLIT_CUSTOMER = False      # structuring on a second customer
LINK_TRANSFER = False       # a transfer from the second customer to the first
STRUCT_TAG = "rf_cash_structuring"
FUNNEL_START = date(2025, 2, 24)
FUNNEL_REPLACE = "cash_deposits"
HISTORY_START = "2024-07-01"
OUTFLOW_SHARE = None        # build the wire at this share instead of the setting's
TAGGED_BILL_PAY = False     # a tagged bill payment in the funnel (outside c4's scope)
EXTRA_ATM = False           # an untagged ATM withdrawal inside the funnel window
OTHER_ACCOUNT_CASH = False  # an untagged cash deposit on the customer's other account in the funnel window
FIXED_CLOCK = False         # every structuring deposit at 11:00 (a mechanical-times tell)

STRUCT_WINDOW = (date(2025, 1, 6), date(2025, 1, 12))
STRUCT = {"n_deposits": 4, "window_days": 4, "deposit_amount": 9000, "n_accounts": 2, "n_branches": 2}
FUNNEL = {"n_deposits": 5, "n_states": 2, "deposit_amount": 4000, "window_days": 10,
          "outflow_channel": "WIRE_OUT", "outflow_ratio": 0.9, "outflow_delay_days": 2}


class Structuring:
    name = "split_cash"

    def propose(self, ctx):
        branches = ctx.world.branches_in("NY")
        out = []
        for i in range(STRUCT["n_deposits"]):
            day = ctx.start + timedelta(days=i)
            when = datetime.combine(day, time(11, 0)) if FIXED_CLOCK else ctx.time_on(f"dep{i}/time", day, 9, 17)
            out.append(ctx.post(f"dep{i}", ctx.accounts[i % 2], "credit", "CASH_DEPOSIT",
                                STRUCT["deposit_amount"], when, branch_id=branches[i % 2].branch_id))
        return out


class Funnel:
    name = "out_of_area_cash"

    def propose(self, ctx):
        states = ("TX", "CA")
        out = []
        last = ctx.start
        for i, offset in enumerate((0, 2, 4, 7, 9)):
            day = ctx.start + timedelta(days=offset)
            last = day
            branch = ctx.world.branches_in(states[i % 2])[0]
            out.append(ctx.post(f"dep{i}", ctx.account, "credit", "CASH_DEPOSIT", FUNNEL["deposit_amount"],
                                ctx.time_on(f"dep{i}/time", day, 9, 12), branch_id=branch.branch_id))
        share = FUNNEL["outflow_ratio"] if OUTFLOW_SHARE is None else OUTFLOW_SHARE
        total = FUNNEL["deposit_amount"] * FUNNEL["n_deposits"] * share
        out.append(ctx.post("wire", ctx.account, "debit", "WIRE_OUT", total,
                            datetime.combine(last + timedelta(days=2), time(12, 0)),
                            counterparty_name="Harbor Property Services", counterparty_country="US"))
        if TAGGED_BILL_PAY:
            out.append(ctx.post("bill", ctx.account, "debit", "BILL_PAY", 1500,
                                datetime.combine(last + timedelta(days=1), time(9, 0))))
        return out


RULES = (
    Payments(name="salary", code="PAYROLL", count=2, amount=Fixed(3000)),
    Payments(name="rent", code="BILL_PAY", count=1, amount=Fixed(1600)),
    Payments(name="card_spend", code="CARD_PURCHASE", count=12, amount=Fixed(40)),
    CashDeposits(count=1, amount=Uniform(100, 200), branch_states=("NY",), name="cash_deposits"),
)


def _customer(world, occupation):
    customer = world.add_customer(occupation=occupation, onboarded="2023-01-09", expected_monthly_volume=6000)
    home = world.branches_in("NY")[0].branch_id
    for opened in ("2023-01-10", "2023-02-14"):
        world.open_account(customer, opened=opened, opening_balance=30000, branch_id=home)
    world.apply_normal_model(customer, start=HISTORY_START, end="2025-06-30", rules=RULES)
    return customer


def build(settings=None):
    world = World(seed=SEED, branch_seed=BRANCH_SEED)
    main = _customer(world, "restaurant manager")
    struct_owner = _customer(world, "nurse") if SPLIT_CUSTOMER else main
    world.intervene(struct_owner, window=STRUCT_WINDOW, rule=Structuring(), replace="cash_deposits",
                    evidence=STRUCT_TAG, name="split_cash", settings=STRUCT)
    if EXTRA_CASH:
        world.post(world.accounts_of(main)[0], "credit", "CASH_DEPOSIT", 500,
                   "2025-01-10 15:00:00", branch_id=world.branches_in("NY")[0].branch_id)
    if LINK_TRANSFER:
        world.transfer(world.accounts_of(struct_owner)[0], world.accounts_of(main)[0], 2500,
                       "2025-01-20 09:30:00")
    funnel_end = FUNNEL_START + timedelta(days=38)
    world.intervene(main, window=(FUNNEL_START, funnel_end), rule=Funnel(), replace=FUNNEL_REPLACE,
                    evidence="rf_funnel_account", name="out_of_area_cash", settings=FUNNEL)
    if EXTRA_ATM:
        world.post(world.accounts_of(main)[0], "debit", "ATM_WITHDRAWAL", 400, "2025-03-06 18:00:00")
    if OTHER_ACCOUNT_CASH:
        world.post(world.accounts_of(main)[1], "credit", "CASH_DEPOSIT", 4000, "2025-03-01 10:30:00",
                   branch_id=world.branches_in("TX")[0].branch_id)
    return world
