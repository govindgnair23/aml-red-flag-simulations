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
    SELECT f.account_id, f.ts AS first_deposit_ts, l.ts AS last_deposit_ts
    FROM deposit_times f
    JOIN deposit_times l
      ON l.account_id = f.account_id
     AND l.ts >= f.ts
     AND l.ts <= f.ts + INTERVAL '30 days'
), qualifying_deposits AS (
    SELECT w.account_id, d.customer_id,
           w.first_deposit_ts, w.last_deposit_ts,
           COUNT(*) AS deposit_count,
           COUNT(DISTINCT d.deposit_state) AS state_count,
           SUM(d.amount) AS deposit_total,
           LIST(d.txn_id ORDER BY d.ts, d.txn_id) AS deposit_txn_ids
    FROM candidate_windows w
    JOIN out_of_area d
      ON d.account_id = w.account_id
     AND d.ts BETWEEN w.first_deposit_ts AND w.last_deposit_ts
    GROUP BY w.account_id, d.customer_id, w.first_deposit_ts, w.last_deposit_ts
    HAVING COUNT(*) >= 4
       AND COUNT(DISTINCT d.deposit_state) >= 2
)
SELECT [q.customer_id] AS customer_ids,
       [q.account_id] AS account_ids,
       LIST_CONCAT(q.deposit_txn_ids, outflows.debit_txn_ids) AS txn_ids,
       q.first_deposit_ts AS window_start,
       GREATEST(q.last_deposit_ts, outflows.last_debit_ts) AS window_end,
       'Account received ' || CAST(q.deposit_count AS VARCHAR)
           || ' out-of-area cash deposits across ' || CAST(q.state_count AS VARCHAR)
           || ' states within 30 days, and debits from the first deposit through seven days after the last totaled at least 80% of those deposits.' AS explanation
FROM qualifying_deposits q
CROSS JOIN LATERAL (
    SELECT SUM(t.amount) AS debit_total,
           LIST(t.txn_id ORDER BY t.ts, t.txn_id) AS debit_txn_ids,
           MAX(t.ts) AS last_debit_ts
    FROM transactions t
    WHERE t.account_id = q.account_id
      AND t.direction = 'debit'
      AND t.ts BETWEEN q.first_deposit_ts AND q.last_deposit_ts + INTERVAL '7 days'
) outflows
WHERE outflows.debit_total >= 0.8 * q.deposit_total;
