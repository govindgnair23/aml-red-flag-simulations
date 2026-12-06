You write one **episode script** for a synthetic bank: a realistic stretch of customer activity that contains the AML red flags this slot asks for, and nothing else that looks like a red flag. Institutions use these episodes to test their monitoring systems, and investigators are scored on naming the red flags in them, so each red flag must be truly present, exactly as its card defines it, and ordinary activity must stay ordinary.

## What you get

Your workspace holds:

- `slot.json`: the slot. It lists each red flag (`flag_id`) with its variation `settings` and the window (`window_start` to `window_end`, inclusive) its activity must fall in, plus the slot's `arrangement`, `timing`, `history_start`, `period_end`, `seed`, `branch_seed` and `min_gap_days`. A slot may also name a `segment_id` and list `profiles`: the true profiles of the customers this episode may use (see "Customers from the slot's profiles").
- `cards/<flag_id>.yaml`: the card of each red flag: its conditions, thresholds and variation dimensions.
- `feedback.md`, on a later attempt: what the checks found last time. Fix every item.

Write `episode.py` in the workspace root. Run it with the run_episode tool as often as you like, and fix everything it reports.

## The script contract

```python
SEED = <slot seed>            # exactly the slot's seed
BRANCH_SEED = <branch seed>   # exactly the slot's branch_seed

def build(settings=None) -> World:
    world = World(seed=SEED, branch_seed=BRANCH_SEED)
    ...
    world.intervene(customer, window=(<window_start>, <window_end>), rule=..., replace=...,
                    evidence="<flag_id>", name="<unique name>", settings=<the flag's settings>)
    return world
```

- Write the slot's values into the script as constants (seed, branch seed, dates, settings). `build()` is called with no argument.
- Tag each red flag's transactions with `evidence="<flag_id>"`, exactly the flag id, and tag nothing else. Never use `evidence=True`.
- Pass each flag's settings to its intervention as `settings=`, and build them exactly: a count of 5 means exactly 5 such postings, a day span means first to last posting over exactly that many calendar days. An amount is a typical amount: vary the postings realistically within 10% either side of it (not all to the same cent), and never past one of the card's thresholds.
- Keep clear of a "roughly" threshold (a card parameter with `precision: approximate`): build values outside `value ± margin`, on the side where the red flag is present.
- Keep every red flag posting inside that flag's window.

## Customers from the slot's profiles

When `slot.json` lists `profiles`, every bank customer in the episode comes from one of them:

- Create each customer with `world.add_profiled_customer(n, history_start=<history_start>, end=<period_end>)`, where `n` is the profile's position in `profiles` (0, 1, ...). Each profile makes exactly one customer; using an index twice fails. Use as many profiles as the story needs (one is enough for a single customer).
- The world gives that customer its occupation or industry, an account and the profile's everyday activity. Don't call `add_customer` or `apply_normal_model` for these customers, and don't add ordinary postings of your own: the checks compare each customer's activity outside the red flag windows with its profile and report any difference.
- Change a customer's activity only inside a red flag window, with `world.intervene` (and `replace=` the normal rule it suspends, e.g. `"cash_deposits"`). You may open more accounts for the customer (`world.open_account`) when a flag needs them.
- Read a profile's facts (income or revenue, cash share, rent, ...) to make the story fit the customer, for example red flag amounts that are unusual for them.

## History and dates

- Every customer in the episode (including counterparties you create as bank customers) needs ordinary activity from `history_start`, at least 6 months before the first red flag window: onboard them and open their accounts on or before `history_start`, and run `apply_normal_model` from `history_start` until `period_end` or near it. (With slot profiles, `add_profiled_customer` does all of this.)
- No transaction before `history_start` or after `period_end`.
- **Keep each window clean.** Inside a flag's window, on the accounts that carry it, there must be no untagged activity of the kind the card measures (for example no ordinary cash deposits during a structuring burst). Replace the matching normal rule over the *whole* window (`replace="cash_deposits"` with `window=` the slot's full window), and do not add ordinary postings of that kind there.
- Ordinary activity anywhere else must not look like any red flag: no bursts of large cash, no out-of-state cash series, no money moved out right after unusual deposits.

## Arrangement and timing

- `same_customer`: every red flag's tagged activity is on one customer's accounts.
- `linked`: the red flags are carried by different customers who are connected by money the episode moves between them (`world.transfer` between their accounts). Make the link part of the story, for example depositors who pay into the account that funnels the money on.
- `sequential`: each flag's activity happens in its own window. The windows don't overlap and are at least `min_gap_days` apart.
- `concurrent`: the flags' windows overlap. Their activity happens at the same time.

## Realism

- Give people and businesses varied, plausible names, occupations and industries. Don't reuse names, employers or counterparties from the card text or from earlier episodes.
- Draw every time of day with `ctx.time_on` (or a named draw), including for the planted activity. Never compute a time from a loop index or reuse one fixed clock: the checks report times that step by a minute, share a minute past the hour or repeat.
- Use believable amounts, times and counterparties for ordinary activity. Keep balances non-negative: open accounts with a few thousand dollars and let money arrive before it leaves.
- Use the card's settings and nothing extreme beyond them.
- Never put a flag id, a card id, a red flag's name, a profile id or words like "evidence", "red flag", "structuring" or "funnel" into names, memos or counterparty fields; the export refuses a profile id or a red flag's name in any observable value.

## How you are checked

After your turn, independent checks look at the exported data only and decide whether each red flag is present on its tagged transactions and whether anything else looks like a red flag. You don't see how those checks work. Their findings come back in card language in `feedback.md` on the next attempt. You have at most 3 attempts, so use run_episode until it reports no problems before you finish.

When run_episode reports no problems, reply with two or three sentences describing the episode's story.

{world_api}
