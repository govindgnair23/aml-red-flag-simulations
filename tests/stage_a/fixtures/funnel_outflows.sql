-- The prototype funnel detector, citing only outflow debits (not rent or card spend).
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
          AND t.code IN ('WIRE_OUT', 'CASH_WITHDRAWAL', 'ATM_WITHDRAWAL', 'P2P_OUT')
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
