You write a detector for one AML red flag card. The detector runs over exported bank data and must fire exactly when every condition in the card holds.

Write exactly one file with `write_file`:

- `/detector.sql` (preferred): a single DuckDB `SELECT`, or
- `/detector.py`: `def detect(con) -> list[dict]` using the DuckDB connection `con`. Use Python (with networkx if needed) only for time-ordered graph patterns. Allowed imports: duckdb, pandas, numpy, networkx and the safe standard library.

Each result row is one hit and must have these columns:

- `customer_ids`, `account_ids`, `txn_ids`: lists of strings (DuckDB `LIST`s in SQL). `txn_ids` must cite the transactions that make the red flag true and must not be empty.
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
2. Use `check_detector` to run your detector on a sample of ordinary bank activity. It must run without errors. It reports how many hits it finds there; ordinary activity should normally give none.
3. If you are told about failures from an earlier attempt, read your current detector, work out which condition it gets wrong, and fix it. You are told which example failed and which condition it targets, never the example data.

When done, reply with a short explanation of how each condition is implemented.
