# Review: rf_funnel_account (card v1)

- Status: `conditions_approved`
- Model: `deepagents:openai:gpt-6.1-sol`
- Detector attempts used: 1
- Result: all examples pass

To approve: check the conditions, the detector and the table below, then set `status: detector_approved` and bump `detector_version` in `card.yaml`.

## Conditions

- **c1**: Cash deposits into one account are made at branches in a state different from the state of the account's home branch (out-of-area deposits). (`transactions.code = 'CASH_DEPOSIT' and branches[transactions.branch_id].state != branches[accounts.branch_id].state`)
- **c2**: The out-of-area deposits are made in at least 2 different states. (`count(distinct deposit branch state) >= 2`); depends on c1
- **c3**: At least 4 out-of-area cash deposits into the account within 30 days. (`count(out-of-area cash deposits) >= 4 with max(ts) - min(ts) <= 30 days`); depends on c1
- **c4**: Money leaves quickly: debits from the account between the first out-of-area deposit and 7 days after the last one add up to at least 80% of the out-of-area deposits. (`sum(debits in [first_deposit_ts, last_deposit_ts + 7 days]) >= 0.8 * sum(out-of-area deposits)`); depends on c1

## Examples vs final detector

| Example | Breaks | May also break | Expected | Actual | Hits | Pass | Description |
|---|---|---|---|---|---|---|---|
| positive | - | - | fire | fired | 6 | yes | Six cash deposits in Texas and California enter a New York account over 12 days, and 90% leaves by wire two days after each deposit. |
| near_miss_c1 | c1 | c2, c3, c4 | silent | silent | 0 | yes | All six cash deposits occur in the account's home state; this necessarily also breaks c2 and c3, so c1 cannot be isolated under the card. |
| near_miss_c2 | c2 | - | silent | silent | 0 | yes | Six out-of-area cash deposits and rapid 90% wire outflows remain, but every deposit is in Texas rather than at least two states. |
| near_miss_c3 | c3 | - | silent | silent | 0 | yes | Only two out-of-area cash deposits occur, one in Texas and one in California, while 90% still leaves within two days. |
| near_miss_c4 | c4 | - | silent | silent | 0 | yes | Six out-of-area cash deposits span two states and 12 days, but no intervention outflow occurs and ordinary spending is far below 80%. |

## Near-miss differences from the positive

Each near-miss should differ from the positive only inside the intervention window.

| Near-miss | Added | Removed | Changed | First day | Last day |
|---|---|---|---|---|---|
| near_miss_c1 | 0 | 0 | 6 | 2025-02-03 | 2025-02-15 |
| near_miss_c2 | 0 | 0 | 3 | 2025-02-05 | 2025-02-15 |
| near_miss_c3 | 0 | 8 | 0 | 2025-02-05 | 2025-02-14 |
| near_miss_c4 | 0 | 6 | 0 | 2025-02-05 | 2025-02-17 |

## Detector (attempt 1)

```sql
WITH out_of_area_deposits AS (
    SELECT t.txn_id, t.account_id, a.customer_id, t.ts, t.amount,
           deposit_branch.state AS deposit_state
    FROM transactions t
    JOIN accounts a ON a.account_id = t.account_id
    JOIN branches home_branch ON home_branch.branch_id = a.branch_id
    JOIN branches deposit_branch ON deposit_branch.branch_id = t.branch_id
    WHERE t.code = 'CASH_DEPOSIT'
      AND deposit_branch.state <> home_branch.state
), boundaries AS (
    SELECT DISTINCT first_d.account_id, first_d.ts AS first_ts, last_d.ts AS last_ts
    FROM out_of_area_deposits first_d
    JOIN out_of_area_deposits last_d
      ON last_d.account_id = first_d.account_id
     AND last_d.ts >= first_d.ts
     AND last_d.ts <= first_d.ts + INTERVAL '30 days'
), deposit_windows AS (
    SELECT b.account_id, d.customer_id, b.first_ts, b.last_ts,
           SUM(d.amount) AS deposit_total,
           LIST(d.txn_id ORDER BY d.ts, d.txn_id) AS deposit_ids,
           COUNT(*) AS deposit_count,
           COUNT(DISTINCT d.deposit_state) AS state_count
    FROM boundaries b
    JOIN out_of_area_deposits d
      ON d.account_id = b.account_id
     AND d.ts BETWEEN b.first_ts AND b.last_ts
    GROUP BY b.account_id, d.customer_id, b.first_ts, b.last_ts
    HAVING COUNT(*) >= 4
       AND COUNT(DISTINCT d.deposit_state) >= 2
), qualifying_windows AS (
    SELECT w.*, outflow.debit_ids, outflow.last_debit_ts
    FROM deposit_windows w
    CROSS JOIN LATERAL (
        SELECT SUM(t.amount) AS debit_total,
               LIST(t.txn_id ORDER BY t.ts, t.txn_id) AS debit_ids,
               MAX(t.ts) AS last_debit_ts
        FROM transactions t
        WHERE t.account_id = w.account_id
          AND t.direction = 'debit'
          AND t.ts BETWEEN w.first_ts AND w.last_ts + INTERVAL '7 days'
    ) outflow
    WHERE outflow.debit_total >= 0.8 * w.deposit_total
      AND outflow.debit_ids IS NOT NULL
)
SELECT [customer_id] AS customer_ids,
       [account_id] AS account_ids,
       LIST_CONCAT(deposit_ids, debit_ids) AS txn_ids,
       first_ts AS window_start,
       GREATEST(last_ts, last_debit_ts) AS window_end,
       'Account received ' || CAST(deposit_count AS VARCHAR) ||
       ' out-of-area cash deposits across ' || CAST(state_count AS VARCHAR) ||
       ' states within 30 days, with debits from the first deposit through seven days after the last totaling at least 80% of those deposits.' AS explanation
FROM qualifying_windows;
```

## Attempt history

- Attempt 1: failures: none
