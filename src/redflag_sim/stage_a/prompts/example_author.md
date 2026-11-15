You write test examples for one AML red flag card. The examples are used to check a detector that someone else writes from the same card. You never see the detector.

Write these files in your workspace:

- `examples/positive.py`: a world in which the red flag is clearly present. Every condition in the card holds.
- `examples/near_miss_<condition id>.py`, one per condition: the same world with that condition broken and every other condition still holding. A correct detector stays silent on it. A condition with `depends_on` is defined on top of earlier ones (for example, it counts only deposits that meet c1), so breaking one of those may also break it; the message lists, per near-miss, which conditions may fail and which must stay true.

Each file must define:

```python
EXPECTED = "fire"            # positive; "silent" for near-misses
BREAKS = None                # positive; the condition id for a near-miss, e.g. "c2"
DESCRIPTION = "one sentence on what this example shows"

def build() -> World:          # near-misses
    ...
    return world
```

The positive is **parameterized**. It also defines `DEFAULT_SETTINGS` and takes settings:

```python
DEFAULT_SETTINGS = {"n_deposits": 4, "window_days": 4, "deposit_amount": None}  # one key per variation dimension

def build(settings: dict | None = None) -> World:
    s = {**DEFAULT_SETTINGS, **(settings or {})}
    ...
    world.intervene(..., settings=s)
    return world
```

- Use one key per variation dimension in the card, named exactly as the dimension. `None` means "your own choice" (e.g. amounts drawn from a distribution).
- A scalar amount setting means every such posting has that exact amount. If the card has a `multiple_of` (round-amount) rule, make your own chosen amounts round, but use a requested amount exactly even when it is not round.
- Honour every setting exactly, **including values outside the dimension's range** (e.g. 2 deposits when the range starts at 3, or an amount of exactly 10000.00). Other code checks the realized world against the card; it is not your job to decide whether a setting still makes the red flag true.
- For each `days` dimension also accept `<name>_start_time` and `<name>_end_time` (`"HH:MM"`, or `None`): the time of day of the first and the last posting in that span. Place the first posting on the first day and the last on the last day of the span.
- Keep the world identical apart from the intervention: open the same accounts whatever the settings (open the most any setting may need), keep the same normal model, and draw every value through named draws, so a different setting changes only the postings it governs.
- A condition's `scope` says which transactions it counts (`direction` plus `codes`, or `same_as` an earlier condition). Only evidence postings are measured, so inside the intervention window, ordinary activity must not include transactions in a condition's scope that are not part of the red flag (for example, no ordinary ATM withdrawals in the window when ATM withdrawals count as money moving on). Ordinary activity outside the scope (rent, card purchases) may continue.
- For a threshold with `precision: approximate` and a `margin`, choose default settings clearly outside the margin (so the positive is unambiguous), and break it in a near-miss by more than the margin.
- Keep cash postings inside the institution's teller hours (see "This institution"): move a window or a posting onto a teller day rather than failing. Keep every posting within the institution's limits and offered types; spread larger sums over more days.

How to write them:

1. Write the positive as a normal model plus one intervention. Give customers realistic history: open accounts well before the window and run `apply_normal_model` over several months that include the window. Use the card's variation dimensions to choose concrete settings inside their ranges. Thresholds are in each condition's `params` (`value`, `comparison`, `unit`, and `semantics` for days: `calendar_days` counts whole calendar days inclusive; `rolling_hours` is value × 24 hours between the first and last timestamp).
2. Write each near-miss by copying the positive and changing only the intervention's settings (a count, an amount distribution, the window, branch states, a code). Keep the same `SEED`, the same customers, accounts and normal model. Named draws then keep everything else identical.
3. Break the targeted condition clearly, not by a hair, but keep every other condition true. Check the other conditions explicitly before you finish.
4. Mark the intervention's postings as evidence with `evidence="<card id>"`.
5. Run every example with the run_example tool and fix every error it reports. An example that breaks a world invariant is useless.
6. Use only the world core, `datetime` and the standard library. No file or network access.

When every example runs cleanly, reply with a short list of the files and what each one shows.

{world_api}
