# Review: rf_cash_structuring (card v1)

- Status: `conditions_approved`
- Model: `gpt-6.1-sol`
- Detector attempts used: 1
- Result: all examples pass

To approve: check the conditions, the detector and the table below, then set `status: detector_approved` and bump `detector_version` in `card.yaml`.

## Conditions

- **c1**: The deposits are cash deposits. (`transactions.code = 'CASH_DEPOSIT'`)
- **c2**: Each counted deposit is just under the CTR threshold. (`8000 <= transactions.amount < 10000`)
- **c3**: At least 3 such deposits. (`count(deposits meeting c1 and c2) >= 3`)
- **c4**: All counted deposits fall within 5 consecutive calendar days and belong to the same customer, possibly across several of that customer's accounts. (`max(ts) - min(ts) < 5 days over the counted deposits, grouped by accounts.customer_id`)

## Examples vs final detector

| Example | Breaks | Expected | Actual | Hits | Pass | Description |
|---|---|---|---|---|---|---|
| positive | - | fire | fired | 2 | yes | One customer makes four cash deposits of $8,800–$9,400 across two accounts and two branches within four calendar days. |
| near_miss_c1 | c1 | silent | silent | 0 | yes | The same four near-threshold deposits arrive as checks rather than cash. |
| near_miss_c2 | c2 | silent | silent | 0 | yes | The same four cash deposits are only $3,000–$4,000 each, far below the near-threshold band. |
| near_miss_c3 | c3 | silent | silent | 0 | yes | Only two near-threshold cash deposits occur, below the minimum count of three. |
| near_miss_c4 | c4 | silent | silent | 0 | yes | Four near-threshold cash deposits are spaced a week apart, so no five-day window contains even two. |

## Near-miss differences from the positive

Each near-miss should differ from the positive only inside the intervention window.

| Near-miss | Added | Removed | Changed | First day | Last day |
|---|---|---|---|---|---|
| near_miss_c1 | 0 | 0 | 4 | 2025-03-10 | 2025-03-13 |
| near_miss_c2 | 0 | 0 | 4 | 2025-03-10 | 2025-03-13 |
| near_miss_c3 | 0 | 2 | 0 | 2025-03-12 | 2025-03-13 |
| near_miss_c4 | 0 | 0 | 3 | 2025-03-17 | 2025-03-31 |

## Detector (`detector.sql`)

```sql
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
```

## Attempt history

- Attempt 1: failures: none
