# Review: rf_cash_structuring (card v1)

- Status: `conditions_approved`
- Model: `deepagents:openai:gpt-6.1-sol`
- Detector attempts used: 1
- Result: all examples pass

To approve: check the conditions, the detector and the table below, then set `status: detector_approved` and bump `detector_version` in `card.yaml`.

## Conditions

- **c1**: The deposits are cash deposits. (`transactions.code = 'CASH_DEPOSIT'`)
- **c2**: Each counted deposit is just under the CTR threshold. (`8000 <= transactions.amount < 10000`)
- **c3**: At least 3 such deposits. (`count(deposits meeting c1 and c2) >= 3`); depends on c1, c2
- **c4**: All counted deposits fall within 5 consecutive calendar days and belong to the same customer, possibly across several of that customer's accounts. (`max(ts) - min(ts) < 5 days over the counted deposits, grouped by accounts.customer_id`); depends on c1, c2

## Examples vs final detector

| Example | Breaks | May also break | Expected | Actual | Hits | Pass | Description |
|---|---|---|---|---|---|---|---|
| positive | - | - | fire | fired | 2 | yes | One customer makes four cash deposits of $8,800–$9,400 across two accounts and two branches within four calendar days. |
| near_miss_c1 | c1 | c3, c4 | silent | silent | 0 | yes | The same four near-threshold deposits arrive as checks rather than cash. |
| near_miss_c2 | c2 | c3, c4 | silent | silent | 0 | yes | The same four cash deposits are only $3,000–$4,000 each, far below the near-threshold band. |
| near_miss_c3 | c3 | - | silent | silent | 0 | yes | Only two near-threshold cash deposits occur, below the minimum count of three. |
| near_miss_c4 | c4 | - | silent | silent | 0 | yes | Four near-threshold cash deposits are spaced a week apart, so no five-day window contains even two. |

## Near-miss differences from the positive

Each near-miss should differ from the positive only inside the intervention window.

| Near-miss | Added | Removed | Changed | First day | Last day |
|---|---|---|---|---|---|
| near_miss_c1 | 0 | 0 | 4 | 2025-03-10 | 2025-03-13 |
| near_miss_c2 | 0 | 0 | 4 | 2025-03-10 | 2025-03-13 |
| near_miss_c3 | 0 | 2 | 0 | 2025-03-12 | 2025-03-13 |
| near_miss_c4 | 0 | 0 | 3 | 2025-03-17 | 2025-03-31 |

## Detector (attempt 1)

```sql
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
```

## Attempt history

- Attempt 1: failures: none
