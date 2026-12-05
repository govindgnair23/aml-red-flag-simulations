# World core API (`redflag_sim.world`)

```python
from redflag_sim.world import World, Uniform, Normal, LogNormal, IntRange, Choice, Fixed, Poisson
from redflag_sim.world.rules import CashDeposits, Payments, RuleContext, DEFAULT_RETAIL_RULES
```

## Building a world

- `world = World(seed=SEED)`: every random value comes from a named draw of this seed.
- `world.add_customer(occupation=..., onboarded="YYYY-MM-DD", type="individual"|"business", name=None, country="US", expected_monthly_volume=None, segment="retail") -> Customer`
- `world.open_account(customer, opened="YYYY-MM-DD", opening_balance=0, product="checking", branch_id=None, allow_overdraft=False) -> Account`. Without `branch_id`, a home branch is drawn. `account.branch_id` is the home branch.
- `world.branches`: list of `Branch(branch_id, city, state, country)`. `world.branches_in("TX")` lists a state's branches. States available: NY, NJ, PA, IL, TX, AZ, CA, FL, GA.
- `world.add_profiled_customer(n, history_start="YYYY-MM-DD", end="YYYY-MM-DD") -> Customer`: (Stage B slots with `profiles` only) a customer made from slot profile `n` (an index into the slot's `profiles`, each used once): its declared occupation or industry, one account opened by `history_start` and the profile's everyday activity from `history_start` to `end`. Its normal rules keep their usual names (`salary`, `rent`, `card_spend`, `cash_deposits`, `atm_withdrawals`; businesses `card_settlements`, `supplier_payments`, `staff_payroll`, `cash_deposits`, `rent`), so `world.intervene(..., replace=...)` works the same way. Don't call `apply_normal_model` for it.
- `world.apply_normal_model(customer, start=..., end=..., rules=DEFAULT_RETAIL_RULES, account=None)`: everyday activity on `account` (default: the customer's first account), generated month by month and kept inside `[start, end]`. `start` must be on or after the account's open date. Default rules: `salary` (payroll on the 1st and 15th, a weekend pay day rolls to Monday), `rent` (3rd–5th), `card_spend`, `cash_deposits` (an occasional teller deposit), `atm_withdrawals`. Keep an opening balance of a few thousand dollars so early spending can't overdraw.
- `world.intervene(customer, window=(start, end), rule=<Rule>, replace=None|"<normal rule name>", evidence=True|"<flag id>"|False, name=None, account=None, settings=None)`: the red-flag behavior. `replace` suspends that normal rule inside the window. Postings from `rule` must fall inside the window and are tagged as evidence. `settings` (a dict of JSON values) records the variation settings the intervention was built with; pass the positive's settings here.
- `world.post(account, direction, code, amount, ts, key=None, counterparty_name=None, counterparty_account=None, counterparty_country=None, branch_id=None, memo=None, evidence=False)` and `world.transfer(src, dst, amount, ts, code_out="INTERNAL_TRANSFER_OUT", code_in="INTERNAL_TRANSFER_IN", key=None, memo=None, evidence=None)` add single postings. Prefer interventions.

## Rules

A rule is any object with a `name: str` and `propose(self, ctx: RuleContext) -> list[Transaction]`. Use only `ctx` for randomness and postings:

- `ctx.start`, `ctx.end` (dates, inclusive), `ctx.days()`, `ctx.business_days()` (Mon–Sat)
- `ctx.account` (the account the model or intervention applies to), `ctx.accounts` (all of the customer's accounts), `ctx.customer`, `ctx.world` (read branches only)
- `ctx.draw(name, dist)`, `ctx.pick(name, options)`, `ctx.time_on(name, day, start_hour, end_hour) -> datetime`, `ctx.fake(name)` (a seeded Faker, e.g. `ctx.fake("p0/party").company()`)
- `ctx.post(name, account, direction, code, amount, ts, **details) -> Transaction`; `name` must be unique within the rule (e.g. `f"dep{i}"`).

Ready-made rules:

- `CashDeposits(count, amount: Distribution, branch_states=None, across_accounts=False, name="cash_deposit_series")`: `count` teller cash deposits on business days in the window, 09:00–17:00. `branch_states=("TX", "CA")` makes them at branches in those states (a state with no branch is an error); `across_accounts=True` spreads them over the customer's accounts.
- `Payments(name, code, count, amount=Fixed(100), counterparty_country="US")`: `count` postings of one code spread over the window.

Distributions: `Fixed(v)`, `Uniform(low, high)`, `IntRange(low, high)` (inclusive), `Normal(mean, sd, low=None, high=None)`, `LogNormal(median, sigma)`, `Poisson(lam)`, `Choice(options, weights=None)`.

## Transaction codes (code: direction, channel)

CASH_DEPOSIT credit CASH · CASH_WITHDRAWAL debit CASH · ATM_WITHDRAWAL debit ATM · CHECK_DEPOSIT credit CHECK · WIRE_IN credit WIRE · WIRE_OUT debit WIRE · ACH_CREDIT credit ACH · ACH_DEBIT debit ACH · PAYROLL credit ACH · BILL_PAY debit ONLINE · CARD_PURCHASE debit CARD · P2P_IN credit P2P · P2P_OUT debit P2P · INTERNAL_TRANSFER_IN credit INTERNAL · INTERNAL_TRANSFER_OUT debit INTERNAL

## Invariants (violations raise `WorldInvariantError`)

- Amounts > 0, rounded half up to cents. Code must match direction.
- No posting before the account opened; accounts not opened before the customer was onboarded.
- Teller cash (CASH channel) only during the institution's teller hours (below), at a known branch (defaults to the account's home branch). Other channels take no `branch_id`.
- Running balances, applied in timestamp order, never go below 0 unless the account has `allow_overdraft=True`. Money must arrive before it leaves.
- The institution's rules below (messages start with `institution profile: `). A daily limit is the sum per account per calendar day, by the owner's customer type (`individual` or `business`).
- Evidence tags and flag ids must never appear in names or memos.

## This institution

The world enforces this institution's profile; you cannot change it, and the pipeline re-checks every build against it. Ordinary activity (`apply_normal_model`) already stays within it.

{institution}
