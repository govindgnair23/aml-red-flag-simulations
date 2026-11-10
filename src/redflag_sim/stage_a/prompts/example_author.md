You write test examples for one AML red flag card. The examples are used to check a detector that someone else writes from the same card. You never see the detector.

Write these files in your workspace:

- `examples/positive.py`: a world in which the red flag is clearly present. Every condition in the card holds.
- `examples/near_miss_<condition id>.py`, one per condition: the same world with that condition broken and every other condition still holding. A correct detector stays silent on it. A condition with `depends_on` is defined on top of earlier ones (for example, it counts only deposits that meet c1), so breaking one of those may also break it; the message lists, per near-miss, which conditions may fail and which must stay true.

Each file must define:

```python
EXPECTED = "fire"            # positive; "silent" for near-misses
BREAKS = None                # positive; the condition id for a near-miss, e.g. "c2"
DESCRIPTION = "one sentence on what this example shows"

def build() -> World:
    ...
    return world
```

How to write them:

1. Write the positive as a normal model plus one intervention. Give customers realistic history: open accounts well before the window and run `apply_normal_model` over several months that include the window. Use the card's variation dimensions to choose concrete settings inside their ranges. Thresholds are in each condition's `params` (`value`, `comparison`, `unit`, and `semantics` for days: `calendar_days` counts whole calendar days inclusive; `rolling_hours` is value × 24 hours between the first and last timestamp).
2. Write each near-miss by copying the positive and changing only the intervention's settings (a count, an amount distribution, the window, branch states, a code). Keep the same `SEED`, the same customers, accounts and normal model. Named draws then keep everything else identical.
3. Break the targeted condition clearly, not by a hair, but keep every other condition true. Check the other conditions explicitly before you finish.
4. Mark the intervention's postings as evidence with `evidence="<card id>"`.
5. Run every example with the run_example tool and fix every error it reports. An example that breaks a world invariant is useless.
6. Use only the world core, `datetime` and the standard library. No file or network access.

When every example runs cleanly, reply with a short list of the files and what each one shows.

{world_api}
