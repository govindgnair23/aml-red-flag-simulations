WITH out_of_area AS (
    SELECT t.txn_id, t.account_id, a.customer_id, t.ts, t.amount,
           deposit_branch.state AS deposit_state
    FROM transactions t
    JOIN accounts a ON a.account_id = t.account_id
    JOIN branches home_branch ON home_branch.branch_id = a.branch_id
    JOIN branches deposit_branch ON deposit_branch.branch_id = t.branch_id
    WHERE t.code = 'CASH_DEPOSIT'
      AND deposit_branch.state <> home_branch.state
), deposit_times AS (
    SELECT DISTINCT account_id, ts FROM out_of_area
), candidate_windows AS (
    SELECT first.account_id, first.ts AS first_ts, last.ts AS last_ts
    FROM deposit_times first
    JOIN deposit_times last ON last.account_id = first.account_id
      AND last.ts >= first.ts
      AND last.ts <= first.ts + INTERVAL '30 days'
), qualifying_deposits AS (
    SELECT w.account_id, d.customer_id, w.first_ts, w.last_ts,
           SUM(d.amount) AS deposit_total,
           COUNT(*) AS deposit_count,
           COUNT(DISTINCT d.deposit_state) AS state_count,
           LIST(d.txn_id ORDER BY d.ts, d.txn_id) AS deposit_ids
    FROM candidate_windows w
    JOIN out_of_area d ON d.account_id = w.account_id
      AND d.ts BETWEEN w.first_ts AND w.last_ts
    GROUP BY w.account_id, d.customer_id, w.first_ts, w.last_ts
    HAVING COUNT(*) >= 4 AND COUNT(DISTINCT d.deposit_state) >= 2
), qualifying_outflows AS (
    SELECT q.account_id, q.customer_id, q.first_ts, q.last_ts,
           q.deposit_total, q.deposit_count, q.state_count, q.deposit_ids,
           SUM(t.amount) AS debit_total,
           MAX(t.ts) AS last_debit_ts,
           LIST(t.txn_id ORDER BY t.ts, t.txn_id) AS debit_ids
    FROM qualifying_deposits q
    JOIN transactions t ON t.account_id = q.account_id
      AND t.direction = 'debit'
      AND t.ts BETWEEN q.first_ts AND q.last_ts + INTERVAL '7 days'
    GROUP BY q.account_id, q.customer_id, q.first_ts, q.last_ts,
             q.deposit_total, q.deposit_count, q.state_count, q.deposit_ids
    HAVING SUM(t.amount) >= 0.8 * q.deposit_total
)
SELECT [customer_id] AS customer_ids,
       [account_id] AS account_ids,
       list_concat(deposit_ids, debit_ids) AS txn_ids,
       first_ts AS window_start,
       greatest(last_ts, last_debit_ts) AS window_end,
       'Account received ' || CAST(deposit_count AS VARCHAR) ||
       ' out-of-area cash deposits across ' || CAST(state_count AS VARCHAR) ||
       ' states within 30 days, and debits from the first deposit through seven days after the last totaled at least 80% of those deposits.' AS explanation
FROM qualifying_outflows;
