WITH qualifying_deposits AS (
    SELECT t.txn_id, t.account_id, a.customer_id, t.ts
    FROM transactions AS t
    JOIN accounts AS a ON a.account_id = t.account_id
    WHERE t.code = 'CASH_DEPOSIT'
      AND t.amount >= 8000
      AND t.amount < 10000
), window_anchors AS (
    SELECT DISTINCT customer_id, ts AS anchor_ts
    FROM qualifying_deposits
)
SELECT
    [w.customer_id] AS customer_ids,
    list(DISTINCT d.account_id ORDER BY d.account_id) AS account_ids,
    list(d.txn_id ORDER BY d.ts, d.txn_id) AS txn_ids,
    min(d.ts) AS window_start,
    max(d.ts) AS window_end,
    'Customer made ' || CAST(count(*) AS VARCHAR) ||
    ' cash deposits, each at least 8,000 and below 10,000, with an elapsed span of less than five days across their accounts.' AS explanation
FROM window_anchors AS w
JOIN qualifying_deposits AS d
  ON d.customer_id = w.customer_id
 AND d.ts >= w.anchor_ts
 AND d.ts < w.anchor_ts + INTERVAL '5 days'
GROUP BY w.customer_id, w.anchor_ts
HAVING count(*) >= 3;
