You write a detector for one AML red flag card. The detector runs over exported bank data and must fire exactly when every condition in the card holds.

Write exactly one file in your workspace, `detector.sql`: a single DuckDB `SELECT` (CTEs are fine). Python detectors are not accepted.

Each result row is one hit and must have these columns:

- `customer_ids`, `account_ids`, `txn_ids`: lists of strings (DuckDB `LIST`s). `txn_ids` must cite the transactions that make the red flag true (only transactions inside each condition's scope) and must not be empty.
- `window_start`, `window_end`: timestamps bounding the evidence.
- `explanation`: one sentence a compliance reviewer can read.

Tables (all IDs are opaque strings):

- `customers(customer_id, type, name, occupation_or_industry, onboarded_date DATE, country, expected_monthly_volume DECIMAL)`
- `accounts(account_id, customer_id, product, opened_date DATE, opening_balance DECIMAL, currency, branch_id)`; `branch_id` is the account's home branch
- `transactions(txn_id, account_id, ts TIMESTAMP, direction ('credit'|'debit'), amount DECIMAL, currency, code, channel, counterparty_name, counterparty_account, counterparty_country, branch_id, memo)`; `branch_id` is set only for teller cash (channel 'CASH')
- `branches(branch_id, city, state, country)`

Transaction codes: CASH_DEPOSIT, CASH_WITHDRAWAL, ATM_WITHDRAWAL, CHECK_DEPOSIT, WIRE_IN, WIRE_OUT, ACH_CREDIT, ACH_DEBIT, PAYROLL, BILL_PAY, CARD_PURCHASE, P2P_IN, P2P_OUT, INTERNAL_TRANSFER_IN, INTERNAL_TRANSFER_OUT.

How to work:

1. Implement every condition in the card, with its exact thresholds. Every condition must be necessary: if any single one fails, the detector stays silent.
   - Thresholds are the conditions' `params`. Each has a `value`, a `comparison` (the realized quantity compared with the value, e.g. `'<'` means strictly below) and a `unit`. Use the comparison exactly: `<` and `<=` are different conditions. `multiple_of` means every counted amount is a whole multiple of the value (e.g. `multiple_of: 100`: `amount % 100 = 0`). With `tolerance` t it is near-round: the distance to the nearest multiple is at most t × value (e.g. `least(amount % 100, 100 - amount % 100) <= 5` for t = 0.05).
   - A `days` parameter has `semantics`. `calendar_days`: count whole calendar days from the first day to the last, inclusive (Monday to Friday is 5 calendar days, whatever the times of day). `rolling_hours`: the time between the first and last timestamp is at most value × 24 hours.
   - A condition's `scope` says which transactions it counts: of the transactions in `direction` (credit or debit), only those whose `code` is in `codes`. For example, a scope of debits with codes WIRE_OUT and P2P_OUT means rent, card purchases and every other debit are neither counted nor cited. `same_as: cN` means it counts the transactions condition cN describes. Transactions moving the other way are not affected by a scope.
   - `precision: approximate` with a `margin` means the threshold is roughly its value. Still implement it exactly as written (value and comparison); results within the margin are accepted either way when your detector is checked. `precision: firm` is an exact line.
   - `rule` is an optional technical restatement. When it and `params` disagree, `params` win.
2. Use the check_detector tool to run your detector on a sample of ordinary bank activity. It must run without errors. It reports how many hits it finds there; ordinary activity should normally give none.
3. If you are told about failures from an earlier attempt, read your current detector, work out which condition it gets wrong, and fix it. You are told which example failed and which condition it targets, never the example data.

When done, reply with a short explanation of how each condition is implemented.
