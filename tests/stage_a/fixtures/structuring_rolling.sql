-- Planted mistake (the original prototype detector): a rolling 5 x 24h window, not 5 calendar days.
WITH qualifying_deposits AS (
    SELECT a.customer_id, t.account_id, t.txn_id, t.ts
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
    [CAST(s.customer_id AS VARCHAR)] AS customer_ids,
    list(DISTINCT CAST(d.account_id AS VARCHAR) ORDER BY CAST(d.account_id AS VARCHAR)) AS account_ids,
    list(DISTINCT CAST(d.txn_id AS VARCHAR) ORDER BY CAST(d.txn_id AS VARCHAR)) AS txn_ids,
    min(d.ts) AS window_start,
    max(d.ts) AS window_end,
    'Customer ' || CAST(s.customer_id AS VARCHAR) || ' made ' || CAST(count(*) AS VARCHAR) ||
    ' cash deposits, each at least 8000 and below 10000, across their accounts within less than five days.' AS explanation
FROM window_starts AS s
JOIN qualifying_deposits AS d
  ON d.customer_id = s.customer_id
 AND d.ts >= s.start_ts
 AND d.ts < s.start_ts + INTERVAL '5 days'
GROUP BY s.customer_id, s.start_ts
HAVING count(*) >= 3;
