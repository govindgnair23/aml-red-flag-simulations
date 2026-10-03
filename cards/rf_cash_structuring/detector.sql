WITH qualifying_deposits AS (
    SELECT
        a.customer_id,
        t.account_id,
        t.txn_id,
        t.ts
    FROM transactions AS t
    JOIN accounts AS a ON a.account_id = t.account_id
    WHERE t.code = 'CASH_DEPOSIT'
      AND t.amount >= 8000
      AND t.amount < 10000
),
window_starts AS (
    SELECT DISTINCT customer_id, ts AS start_ts
    FROM qualifying_deposits
)
SELECT
    list_value(s.customer_id) AS customer_ids,
    list(DISTINCT d.account_id ORDER BY d.account_id) AS account_ids,
    list(DISTINCT d.txn_id ORDER BY d.txn_id) AS txn_ids,
    min(d.ts) AS window_start,
    max(d.ts) AS window_end,
    'Customer made ' || CAST(count(DISTINCT d.txn_id) AS VARCHAR) ||
    ' cash deposits, each at least 8000 and below 10000, within a period strictly shorter than five days across the cited accounts.' AS explanation
FROM window_starts AS s
JOIN qualifying_deposits AS d
  ON d.customer_id = s.customer_id
 AND d.ts >= s.start_ts
 AND d.ts < s.start_ts + INTERVAL '5 days'
GROUP BY s.customer_id, s.start_ts
HAVING count(DISTINCT d.txn_id) >= 3;
