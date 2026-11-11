-- Correct for the card: 8000 <= amount < 10000, at least 3 within 5 calendar days.
WITH qualifying AS (
    SELECT a.customer_id, t.account_id, t.txn_id, t.ts, CAST(t.ts AS DATE) AS day
    FROM transactions AS t
    JOIN accounts AS a ON a.account_id = t.account_id
    WHERE t.code = 'CASH_DEPOSIT'
      AND t.amount >= 8000
      AND t.amount < 10000
),
starts AS (
    SELECT DISTINCT customer_id, day AS start_day FROM qualifying
)
SELECT
    [s.customer_id] AS customer_ids,
    list(DISTINCT q.account_id ORDER BY q.account_id) AS account_ids,
    list(DISTINCT q.txn_id ORDER BY q.txn_id) AS txn_ids,
    min(q.ts) AS window_start,
    max(q.ts) AS window_end,
    'At least 3 cash deposits of 8000 to under 10000 within 5 calendar days.' AS explanation
FROM starts AS s
JOIN qualifying AS q
  ON q.customer_id = s.customer_id
 AND q.day >= s.start_day
 AND q.day <= s.start_day + 4
GROUP BY s.customer_id, s.start_day
HAVING count(*) >= 3
