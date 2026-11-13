Amount-based red flags: detect the amounts and counts themselves.

- Read thresholds, bands, counts and windows from the card's parameters; do not hard-code other values.
- Aggregate per customer (or account, as the card says) over the stated window, respecting calendar-day or rolling-window semantics.
- Compare with the exact operators the card gives (`<` vs `<=`, `multiple_of` with its tolerance).
- Cite every transaction that makes a condition true, and no others.
