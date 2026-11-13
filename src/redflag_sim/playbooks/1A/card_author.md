Amount-based red flags turn on transaction amounts, thresholds, totals and counts.

- Make every amount, threshold, total and count a typed parameter (`unit: usd` or `unit: count`) with a range, not a fixed number in the text.
- "Just below a threshold" is a band: give the threshold and how far below it still counts, as separate parameters.
- Round amounts use `comparison: multiple_of` with the step (100, 1000), and a `tolerance` only if "near round" counts.
- State the time window as a `days` parameter, and say whether it is calendar days or a rolling window.
- Name the channel or transaction code only if the red flag depends on it.
