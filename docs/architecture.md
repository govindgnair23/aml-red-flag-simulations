# Architecture

This is the canonical description of the system. Requirements and their rationale live in [docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md](brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md). The previous four-agent design is archived in [docs/archive/](archive/) and is historical only.

## Purpose

The system synthesizes labeled **episodes** of transactions that verifiably contain known AML red flags. They are used to:

1. Let an institution measure whether its transaction monitoring system (TMS) detects each red flag (recall).
2. Measure whether an AI investigator can name the red flags present in an episode, out of a list of candidates.

Downstream systems see only the observable CSVs. The answer key is kept separately.

## Flow

```
INTAKE: chat; planned, see Plans 003–004
  red flags (text / advisory)
    → Triage (typed decision): taxonomy tags; confident "not observable" → excluded, with reason; unsure → ask the user
    → Draft cards + structured questions → user answers
         card-level (what the red flag means) → card conditions
         institution-level (what normal looks like) → institution profile (asked once, reused)

INTAKE (redflag_sim.intake): pasted text or an uploaded PDF
  → extract: pypdf text with page markers (or paragraph markers), wrapped as untrusted data
  → split (LLM): individual red flag statements with citations
  → routing (typed decision, intake.routing.TriageRouter): taxonomy tags (primary + secondary,
    1A … 7, 8 = not observable) with probabilities and a plain reason.
    Backend: setting routing_backend = model (default; ModelRouter on REDFLAG_SIM_ROUTER_MODEL,
    default openai:gpt-6-luna) or jev (opt-in, FallbackRouter(JevRouter → ModelRouter)).
    p(8) ≥ 0.8 → excluded with the reason; 8 primary or p(8) ≥ 0.5 → a yes/no question to the user;
    otherwise drafted. Tags are internal (never shown); stored on the intake item, cards.tags, the
    drafted audit record (with the answering backend, its model and any fallback reason) and card.yaml.
  → playbooks.compose(tags): the card author gets the card-author fragments of every routed tag's
    playbook; the card records tags, playbook versions and timeframe phases
  → card author (LLM, one empty workspace per statement): triage.json + card.yaml
    (a refusal after an observable route becomes the user's question too)
  → deterministic checks: required fields exist (else not observable, overriding the model),
    class from the fields (transactions | profile), schema errors fed back ≤ 2 times

STAGE A: once per red flag (offline, approved by a person)
  red flag text
    → Card author (LLM): conditions + thresholds + required fields + variation dimensions
    → Person approves conditions
    → Example author (LLM, separate call): 1 positive + 1 near-miss per condition (breaking it, and at most the conditions that depend on it), written against the world core
    → Detector author (LLM, sandbox): detect() from the card only; iterates until the examples pass
    → Person approves detector → card + detector frozen and versioned in cards/

STAGE B: per run (redflag_sim.stage_b; Plan 2026-11-11-001, Units 1–8 built; the scorer is deferred)
  {approved cards (list_approved_cards), N episodes, targeted flags, run period, seed}
    → Coverage allocator (deterministic): flags k times, compatible multi-flag slots with an
      arrangement (same_customer | linked) and timing (sequential | concurrent), stratified
      settings, dates → N slots; relaxations named
    → Feasibility probe: each slot flag's settings built with the card's positive example
      (sandbox) + settings_mismatches + oracle; resample, relax, report (no model calls)
    → Generator agent, per slot, ≤ 3 attempts: writes episode.py; its run_episode tool builds,
      checks invariants and measures each flag (oracle, clean window, history, arrangement,
      timing); it never runs a detector
    → After each turn: ALL approved detectors once, six-part acceptance rule
         accepted | repairable (card-language feedback into the next attempt) |
         masked (unremovable co-occurrence) | quarantined (disagreement twice) | failed
    → Background customers (one trusted world per run, the run's branch seed and profile)
    → Combine (union, no remapping; ID, key and leak checks) + investigator cuts (episode +
      5–10 background customers) → final check: every detector on the combined data and
      each cut; every label still fires on its evidence, every hit explained
    → Card hashes re-checked → bundle (observable/, investigator/, answer/, scripts/,
      manifest.json) + report.md
    → Ground truth (answer/ground_truth.csv + HOW_TO_EVALUATE.md) for users to score their own
      monitoring system or investigator; a scorer is deferred
```

The model-written compatibility proposer is deferred: with few approved cards the allocator pairs every combination that passes `check_conflicts`.

## Components

| Component | Kind | Responsibility |
|---|---|---|
| Red flag card | Data (YAML) | Source wording, conditions, required fields, variation dimensions, versions |
| World core | Deterministic Python | Customers, accounts, normal-model rules, interventions, named draws, balances, transaction posting, invariants, CSV export, evidence tags |
| Sandbox runner | Deterministic Python | Runs model-written scripts/detectors in a subprocess under the macOS Seatbelt sandbox (no network, writes only to the run, limited reads), with a timeout and limited imports; fails closed |
| Detector runner | Deterministic Python | Loads CSVs into DuckDB, runs detectors, returns `Hit` records |
| Card / example / detector authors | LLM (Deep Agent) | Stage A authoring; each sees only what it must |
| Generator agent | LLM (Deep Agent) | Stage B episode design and script writing |
| Scorer | Deterministic Python | Recall per flag and per variation dimension; investigator precision/recall/F1 |
| Institution profile | Data (YAML, `redflag_sim.world.institution`) | What the institution allows: offered transaction types, hard limits per customer type, teller hours. A guardrail on generated data that every world build obeys; never part of a card or seen by detectors (see Institution profile) |
| Normal-behavior profile (planned, Plan 003) | Data (YAML) | What normal looks like per customer segment (amount/frequency distributions, balances); referenced by card conditions and history generation |
| Decision interface | Python protocol | Typed question in → answer + probability out; used for triage, compatibility and chat flow; backend: frontier model's structured output (default); TypeSafe Jev typed decisions opt-in, with model fallback (see Routing) |
| Coverage allocator | Deterministic Python | Assigns flags, combinations and variation settings to N episodes under coverage constraints |
| Chat adapter | UI layer | Renders structured questions and results; AG-UI / A2UI adapters; the core never depends on it |

## Contracts

### Red flag card (sketch)

```yaml
id: rf_cash_structuring
version: 1
source: {document: "FinCEN ...", citation: "...", text: "..."}
conditions:
  - id: c1
    text: "Cash deposits"
    template: "The deposits are cash deposits made at a teller."
    rule: "code = 'CASH_DEPOSIT'"            # optional technical restatement
  - id: c2
    text: "Each deposit just under the CTR threshold"
    template: "Each counted deposit is at least {min_amount} and below {ctr_threshold}."
    params:
      min_amount:    {value: 8000,  comparison: ">=", unit: usd, why: "..."}
      ctr_threshold: {value: 10000, comparison: "<",  unit: usd, why: "..."}
  - id: c3
    template: "There are at least {min_count} such deposits."
    params: {min_count: {value: 3, comparison: ">=", unit: count, why: "..."}}
    depends_on: [c1, c2]   # counts only deposits meeting c1 and c2
  - id: c4
    template: "All counted deposits fall within {max_days} ..."
    params:
      max_days: {value: 5, comparison: "<=", unit: days, semantics: calendar_days, why: "...",
                 precision: firm}
    depends_on: [c1, c2]
  # funnel c4: an aggregate condition with a confirmed scope and an approximate threshold
  #   params: {min_outflow_ratio: {value: 0.8, comparison: ">=", unit: ratio,
  #                                precision: approximate, margin: 0.05, precision_why: "..."}}
  #   scope: {direction: debit, codes: [WIRE_OUT, CASH_WITHDRAWAL, ATM_WITHDRAWAL, P2P_OUT],
  #           question: "Which money leaving the account counts as moving on?"}
  #   (or scope: {same_as: c1} for a condition that counts what c1 describes)
# Untyped parameters (range only) remain for institution-profile rules, e.g.
#   rule: "monthly_cash > profile.retail.monthly_cash.mean + k * profile.retail.monthly_cash.sd"
#   params: {k: {range: [2, 4]}}
required_fields: [transactions.code, transactions.amount, accounts.customer_id]
variation_dimensions:
  - {name: n_deposits, range: [3, 8], param: c3.min_count, measure: {stat: count, code: CASH_DEPOSIT}}
  - {name: window_days, range: [1, 5], param: c4.max_days, measure: {stat: span_days, code: CASH_DEPOSIT}}
  - {name: deposit_amount, range: [8000, 9999.99], param: [c2.min_amount, c2.ctr_threshold], measure: {stat: amount}}
  - {name: n_branches, range: [1, 4]}                       # unlinked: must not change the verdict
  - {name: outflow_channel, values: [WIRE_OUT, CASH_WITHDRAWAL]}  # categorical dimension
status: draft | meaning_approved | behavior_review | approved | needs_attention (mirror; see the app)
detector_version: 1
notes: "aspects of the red flag left out because they are not observable"
```

Cards are loaded by `redflag_sim.cards.load_card` (`Card`, `Condition`, `Param`, `VariationDimension`). The loader rejects duplicate condition IDs, unknown statuses, variation dimensions with neither `range` nor `values`, and `required_fields` that are not exported columns. `Condition.profile_refs` lists `profile.*` references, which Plan 003 resolves. `needs_attention` marks a card whose detector failed its checks after the maximum number of attempts.

**Typed parameters (R29).** A threshold is a typed `Param`: `value`, `comparison` (`>= > <= < == !=`, read as "realized *comparison* value", or `multiple_of`: every realized amount or count is a whole multiple of the value, for round-dollar rules; an optional `tolerance`, a share of the step from 0 to under 0.5, makes it near-round, e.g. 0.05 with $100 means within $5 of a multiple. It is drafted only when the source says near-round, and the user edits it as a percent on Meaning), `unit` (`count usd days ratio code state`), `semantics` for `days` (`calendar_days`: whole calendar days first-to-last inclusive; `rolling_hours`: value × 24 hours between first and last timestamp), a plain-language `why`, and `confirmed` once a person has settled the semantics. A condition's `template` names its parameters as `{name}`; `cards.render` turns templates into the plain-language sentence with editable fields. **Scope and precision (R62, R63; Plan 2026-11-14-001).** These are optional on load, so older cards keep loading and behave as before.
- *Scope.* A condition with a typed `count`, `usd` or `ratio` threshold is *aggregate* (it sums, counts or compares transactions) and needs a `scope`: `direction` (`credit` or `debit`) plus the `codes` of that direction that count, or `same_as: cN` (a condition in its `depends_on`, adding no filter). A scope filters only rows moving in its direction, so "scoped debits / all out-of-area deposits" needs no second field. `Card.scope_of` follows `same_as`. `Card.measure_for(dimension)` adds the scope of the condition a dimension varies to its measure; the oracle's realized settings, the checks, scenarios and edge questions all measure through it, so they count what the detector author was told to count.
- *Precision.* A numeric threshold (`count usd days ratio`, not `multiple_of`) is `precision: firm` or `approximate` with a `margin` in its own unit (0.05 = 5 points for a ratio, dollars, days), plus `precision_why`. There is no default margin; regulatory amounts are firm. A missing precision behaves as firm. `Card.margins()` lists the approximate ones.
- *Unanswered.* `cards.unanswered(card)` lists missing scopes and precisions in plain words. `set_scope` and `set_param(precision=, margin=)` edit them and bump `version`.

A variation dimension's `param` links it to the parameter(s) it varies, and `measure` says how the world measures its realized value from the evidence postings (`count`, `span_days`, `amount`, `distinct_accounts`, `distinct_branches`, `distinct_branch_states`, `codes`, `debit_credit_ratio`, `outflow_delay_days`). The loader rejects a template or link to an unknown parameter, unknown comparisons, units, semantics or measure stats, scopes with unknown codes or codes of the other direction, `same_as` outside `depends_on`, and an approximate threshold without a positive margin (or a firm one with a margin). `cards.set_param` edits one parameter (value or semantics) and bumps `version`.

### Detector interface

```python
def detect(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """Tables available: customers, accounts, transactions, branches."""

# each row: {customer_ids: [str], account_ids: [str], txn_ids: [str] (non-empty),
#            window_start, window_end, explanation}
# the runner adds flag_id and returns redflag_sim.detect.Hit
```

A `detector.sql` is a single `SELECT` returning those columns (lists as DuckDB `LIST`s). A `detector.py` defines `detect(con)`. **Stage A accepts SQL detectors only.** This was originally because the import guard is not a boundary: a Python detector could open host files (example runs, the answer key) and pass their contents back in error text. The Seatbelt sandbox now denies those reads. Re-enabling Python and networkx detectors is a separate decision: it needs a per-run profile that also hides the run's own `answer/` directory. `run_detector(detector, observable_dir, flag_id=, evidence_txn_ids=)` runs either one in the sandbox: it loads the observable CSVs with explicit types (dates, timestamps and amounts typed; everything else `VARCHAR`), then disables DuckDB file access. It rejects rows with missing columns, non-list IDs, unknown `txn_id`s or reversed windows, and reports `fired` (at least one hit) and `covers_evidence` (every evidence `txn_id` is cited by some hit). Python detectors may import only `duckdb`, `pandas`, `numpy`, `networkx` and safe standard-library modules.

Detectors default to SQL. Network patterns that need time-ordered paths may use Python and networkx, building the graph from the `transactions` table.

### Observable output (CSV)

- `customers.csv`: customer_id, type, name, occupation_or_industry, onboarded_date, country, expected_monthly_volume
- `accounts.csv`: account_id, customer_id, product, opened_date, opening_balance, currency, branch_id
- `transactions.csv`: txn_id, account_id, ts, direction, amount, currency, code, channel, counterparty_name, counterparty_account, counterparty_country, branch_id, memo
- `branches.csv`: branch_id, city, state, country

The exact columns are fixed by Plan 001 (`redflag_sim.world.export.COLUMNS`; a test checks this list against the code). IDs are meaningless, and no column encodes a typology or label. `branches.csv` gives branch geography, which geographic red flags such as funnel accounts need. `transactions.branch_id` is set only for teller (CASH channel) transactions. Timestamps are naive local time, `YYYY-MM-DD HH:MM:SS`; amounts have two decimals.

`export(world, out_dir)` writes the observable tables to `out_dir/observable/` and the evidence tags to `out_dir/answer/evidence.csv` (txn_id, tag; the tag is the flag id the script passed as `evidence=`, or `evidence` for `evidence=True`). Export refuses to write if any observable value contains an evidence tag. Detectors load only `observable/`.

### Answer key (CSV, never shared with the system under test)

- `answer_key.csv`: episode_id, flag_id, card_version, detector_version, evidence_txn_ids, account_ids, variation_settings (JSON)
- `episodes.csv`: episode_id, customer_ids, window_start, window_end, script_path, seed
- The answer key records each card's margins (`Card.margins()`, JSON) next to `variation_settings`. Stage B must not label an episode whose realized settings fall inside a margin (`oracle.margin_hits(card, realized)` non-empty): its ground truth is ambiguous by the card's own definition (R64).

## World model: normal behavior plus interventions

- **Normal model.** Each customer has a set of rules for everyday activity (salary, rent, card spend, occasional cash, ...). Running the rules over a date range produces history. Plan 001 ships a few generic rules. Plan 003 makes them driven by the institution profile (segment → occupation → expected volumes → transactions).
- **Interventions.** A red flag is applied as an intervention: for chosen customers and a time window, it replaces or adds rules, and it may add parties (e.g. out-of-area cash depositors, wire beneficiaries). Rules outside the intervention keep running, so balances and history stay consistent. Interventions on the same rule that are incompatible are reported as a conflict.
- **Named draws.** Every random choice has a name (`<customer>/<period>/<rule>/<field>`), and its value is derived from the world seed plus that name, never from a shared sequential generator. Rerunning with a different intervention leaves every draw outside it identical.
- **Counterfactual replay.** Same seed, same normal model, one intervention changed (e.g. a 9-day window instead of 5). This gives a near-miss that differs from the positive only in the targeted condition.

### World core API and invariants (`redflag_sim.world`)

- `World(seed, branch_seed=None, institution=None)` (`branch_seed` draws branch IDs from a seed of their own, so every world in a Stage B run shares one branch table; `institution` is for trusted callers and tests, and defaults to the profile the sandbox driver set with `use_institution`, else the default profile); `add_customer(occupation=, onboarded=, type=, name=, country=, expected_monthly_volume=, segment=)`; `open_account(customer, opened=, opening_balance=, product=, branch_id=, allow_overdraft=)`; `post(account, direction, code, amount, ts, key=, counterparty_*=, branch_id=, memo=, evidence=)`; `transfer(src, dst, amount, ts, ...)`; `build()`; `balance(account)`; `draw(name, dist)`.
- Customer types are `individual` or `business` (anything else raises). Postings are validated when made (known code, direction matches code, amount > 0 after rounding, not before the account opened, teller cash at a known branch, and the institution profile: the type is offered, the amount is within its per-transaction limit, teller cash is inside teller hours) and applied in `(ts, key)` order on `build()`, where each account's postings of one type on one calendar day stay within the profile's daily limit for the owner's customer type, and running balances must stay ≥ 0 unless the account opted into overdraft. Profile breaches start with `institution profile: ` and say how to stay within the limit. The profile replaces plan 2026-11-15-001's fixed `ATM_DAILY_LIMIT` and branch hours; the default profile keeps both ($1,000 a day at ATMs, Mon–Sat 08:00–18:00).
- Amounts are `Decimal`, rounded half up to cents (9999.995 → 10000.00).
- The opening balance is the account's starting balance, not a transaction row.
- Each posting has a `key` (its draw scope); its `txn_id` is a named draw of that key, so a posting keeps its ID under counterfactual replay. Customer, account and branch IDs are opaque tokens from named draws; names come from Faker seeded per named draw.
- The branch network is fixed (`BRANCH_LOCATIONS`, city/state); branch IDs are drawn per world.
- Normal-model postings the profile forbids (a type not offered, a cap, teller hours) are dropped, deterministically, in `(ts, key)` order; the script's own and intervention postings take each account's daily room first. When the profile removed background income from an account (e.g. no teller cash for a small business), its background debits that would overdraw it are dropped too, so a profile never turns everyday activity into an overdraft the script didn't write. Teller-cash rules draw their days from the teller days and their times inside the teller hours (`RuleContext.business_days`, `teller_time`), so the default profile draws exactly what it did before. Intervention postings are never dropped: they raise.
- `apply_normal_model(customer, start=, end=, rules=DEFAULT_RETAIL_RULES, account=)` runs each rule per calendar month with draws scoped `<customer>/<YYYY-MM>/<rule>/...` (and `<customer>/<rule>/...` for per-customer constants such as salary amount), keeping postings inside `[start, end]` (the account-open check applies after that filter, so a model may start mid-month on the open date). Default retail rules: `salary` (1st and 15th, weekend pay days roll to Monday), `rent` (3rd–5th, after the first payroll), `card_spend`, `cash_deposits`, `atm_withdrawals`.
- `intervene(customer, window=, rule=, replace=, evidence=, name=, account=, settings=)` runs `rule` once over the window with draws scoped `<customer>/iv/<name>/...`; its postings must fall inside the window and carry the evidence tag. `replace` drops that normal rule's postings inside the window. Overlapping replacements of the same rule, or a reused intervention name, raise `InterventionConflict`. `settings` (JSON values) records the variation settings the script built with; `export` writes them to `answer/settings.json` (intervention name → settings), never to `observable/`.
- `world.measure.realized_settings([(dimension, measure)], world_dir)` measures realized settings from an exported world's evidence postings (count, calendar span plus hours and first/last time of day, amount or `[min, max]`, distinct accounts/branches/branch states, codes, debit/credit ratio, outflow delay). It reads only the exported CSVs, so the expected verdict never rests on the script's word.
- A rule is any object with `name` and `propose(ctx: RuleContext) -> list[Transaction]`; it draws only through `ctx` and posts through `ctx.post(...)`. Generic intervention rules: `CashDeposits`, `Payments`.

Sketch of an episode script:

```python
world = World(seed=episode_seed)
maria = world.add_customer(segment="retail", occupation="nurse", onboarded="2025-03-01")
acct = world.open_account(maria, opened="2025-03-01", opening_balance=25_000)
world.apply_normal_model(maria, start="2025-09-01", end="2026-03-31")
world.intervene(
    customer=maria, window=("2026-02-10", "2026-02-15"),
    replace="cash_deposits",
    rule=CashDeposits(count=4, amount=Uniform(9_000, 9_900), channel="CASH"),
    evidence=True,
)
export(world, out_dir)   # redflag_sim.world.export
```

## Institution profile (`redflag_sim.world.institution`; R67–R82, plan 2026-11-15-002)

- **Content.** `Profile`: `offered` (the 15 standard codes; `ALWAYS_OFFERED` = PAYROLL, BILL_PAY, CARD_PURCHASE, ACH_CREDIT, ACH_DEBIT can't be switched off in v1, because everyday activity depends on them; internal transfers in and out go together), `limits[(code, customer_type)] = Limit(daily, per_transaction)` (per account; blank means no cap; limits on a switched-off type are ignored), teller days and hours `[open, close)`. Defaults: ATM $1,000 a day (both types), card purchases $5,000/$10,000 a day, P2P out $2,500/$10,000 a day, every type offered, tellers Mon–Sat 08:00–18:00. `version` counts saves; `sha256()` hashes the content without the version. `posting_problem` and `daily_problems` are the one breach check, used by the world core and the parent's re-check.
- **One resolver.** `institution_runtime.active_profile(paths=None)`: the `REDFLAG_SIM_INSTITUTION` path if set (a missing or malformed file raises `ProfileError`: builds fail closed), else the app home's `workspace/institution.yaml` if saved, else the default. App jobs build under a per-job snapshot (`runs/job<N>_institution.yaml`, named in the env var for that job only), so a save during a job can't mix two profiles.
- **Enforcement (approach A).** `run_example` and `run_build` (Stage A examples, the sweep, Stage B episodes and feasibility probes) copy the profile into the sandbox as `inputs/institution.json`; the drivers call `world.core.use_institution_file` before importing the script, so `World()` enforces it without the script passing anything. A script can still switch it (`use_institution`), so after every sandboxed build the parent re-checks the exported CSVs (`institution_runtime.recheck`: unknown customer types, orphan accounts, unknown codes, every per-posting rule and the daily sums) and a breach fails the build. The parent then writes `answer/institution.json` (version, sha256 and the full profile), replacing the script's copy. The trusted in-process background worlds (`stage_a.tools.background_world(s)`) are built under the active profile; a workspace's cached background is rebuilt when the profile hash changes. The Codex backend copies the active profile into the workspace only for the build tools (`run_example`, `run_episode`; Codex's sandbox can't read the app home); those tool runs are advisory, since the pipeline re-runs every build itself. The detector author never gets a copy: the parent builds its background world, and `check_detector` uses that cache as it is.
- **Who sees it (R76).** The world API section of the example author's and the generator's prompts lists the offered types, the limits per customer type and the teller hours (`authors.world_api`, `prompt_text`). Detector authors, detectors, cards and observable CSVs never see it.
- **Cards meet the profile (`institution_cards`).** `unrunnable(card, profile)`: a condition every code of which (its scope's codes, else its linked dimensions' measure codes) is switched off; `list_approved_cards` leaves such cards out of Stage B and `Service.unrunnable_cards` lists them, but they stay approved (R79, R80). `variant_forbidden`: sweep settings the institution can't build (a switched-off code value, a dimension measured on a switched-off code, an amount over that code's cap for every customer type). Those variants are `not_buildable`: never run, left out of the three-party agreement and listed in `review.md` under "Not buildable at this institution". The decision is the parent's; an institution error a run reports by itself is an example failure. A threshold left with no buildable variant fails the sweep (`SweepResult.uncovered`) and stops further detector attempts. `range_conflicts`: amount ranges past a limit, shown on Meaning as "episodes at this institution will avoid those amounts" (the card is unchanged). `fallback_settings`: one vector per offered value of each code-valued categorical dimension, used when a positive's own defaults use a type that isn't offered (`feasibility.flag_profile`, `probe_flag`'s last fallback). The allocator (`allocate(..., institution=)`) drops switched-off codes from categorical dimensions before stratifying, with a `not_offered` relaxation.
- **Changes.** A Stage A summary records the profile's version and hash and the not-buildable settings; approval records the profile too. `Service.recheck_advised` says "run the check again" when a later profile makes a not-buildable setting buildable (the frozen detector was never checked there); the card is not reopened.

## Customer segments (`redflag_sim.segments`; R83–R97, plan 2026-12-02-001)

A **segment** is a kind of ordinary customer at the institution (for example, salaried retail or a cash-heavy small business). Its template is data; code draws every customer's exact facts from it, generates their activity and checks that what was generated matches.

- **Package.**
  - `vocabulary`: the fixed setting keys, labels, units, activity kinds, industries, occupations and countries. Nothing here comes from a model or a card, and only these words reach observable columns.
  - `template`: `SegmentTemplate` (ranges per setting, institution kind and lines of business) and `validate_template`, which refuses in plain words a template whose costs outrun its income, whose shares can't sum to 100%, whose count range (employees, suppliers, purchases, withdrawals, check deposits, foreign wires) holds no whole number, or that the institution profile can't serve. Versions are immutable once approved.
    - **Institution limits are checked at the high end (R89).** For every code a setting generates, the postings a profile drawn at the template's highest values makes must fit the institution's daily and per-transaction caps for that customer type. Receipts (cash, card settlements, checks) mirror the split `world.rules.Receipts` makes: they fail only when the highest monthly amount (with the peak season and monthly variation) needs more deposits under `CAP_HEADROOM` × cap than a month has days (four of each teller day at a branch, 20 weekdays otherwise). Other rules fail when one posting at the high end is over the cap: salary payroll (half the monthly payroll income), staff payroll runs, the largest regular supplier payment, foreign supplier wires, rent or housing, card purchases and personal checks (at twice their mean), ATM withdrawals (the largest amount) and an individual's foreign wires. So no ordinary posting is dropped and every background customer's rows keep to their true profile; nothing fails at run time.
  - `truth`: `TrueProfile`, the exact facts of one customer, drawn jointly from named draws `{key}/fact/{setting}` (shares sum to 1, costs at most 85% of revenue, opening liquidity covers the first months). Same seed and key give the same customer.
  - `activity`: from a true profile to world-core rules and to the customer's **declared fields**, which are banded (for example the expected monthly volume is floored to a band), never exact figures. Rules keep the default rules' names where they play the same part, so `replace=` works on profiled customers.
  - `verify`: measures a customer's exported rows against their true profile, per account and per whole calendar month, skipping months that touch a red flag's window.
  - `fit`: which segments a card fits, by the activity kinds each condition counts. A condition is met by any one of its alternative codes; multi-flag placement needs a shared segment.
  - `checks`: the check of normal against approved detectors (see Check keys and the run gate).
  - `author`: the drafting agent (see Isolation rules).
  - `builtin` and `builtin/*.yaml`: `retail_salaried` and `small_business`, today's two default behaviours as ready-made templates. They need one approval like any other. Stage A examples and its fixed background worlds keep `DEFAULT_RETAIL_RULES` and `DEFAULT_SMALL_BUSINESS_RULES` unchanged.
- **The one generation path: `World.add_profiled_customer(profile, history_start=, end=)`.** It has two forms.
  1. In the sandbox, `profile` is an **index** into the slot's pinned profiles (`inputs/profiles.json`, set by the driver through `use_slot_profiles`). Each index may be used once; reuse raises `WorldInvariantError`.
  2. On the trusted path (the background, tests), `profile` is a `TrueProfile` or its dict. While slot profiles are pinned, a profile passed whole is accepted only if it equals an unused pinned one, and is then bound to that index.

  The customer gets the declared fields, one account opened on or before `history_start` with the profile's opening balance, and the profile's rules over the period. `check_episode` reports as generator feedback an episode that creates a bank customer without a slot profile, or changes a profiled customer's ordinary activity or its declared fields (type, occupation or industry, expected monthly volume must equal the profile's type and `activity.declared_fields`).
- **`MAX_SLOT_PROFILES = 3`** (`stage_b.spec`) caps an episode at three bank customers; each slot is given that many true profiles from its segment.
- **True profiles are answer-key only.** The exact profiles exist only in `answer/true_profiles.json` (customer ID to profile; the bundle writes the combined file, and `answer/scripts/<episode_id>.profiles.json` holds the slot profiles an episode was built with). Observable CSVs carry only the banded declared fields. A profiled world's `export` writes the file; unprofiled worlds don't.
- **Build inputs.** `inputs/profiles.json` (the slot's pinned profiles) and `inputs/normal_override.json` (the replay override, below) sit beside `inputs/institution.json` in the sandbox. They are pinned build inputs: the same files rebuild the same episode.
- **Seed contract and R92a.** A run never changes normal: with the seed and segments fixed, adding or removing a compatible red flag leaves every ordinary customer's rows byte-identical. For a run with segments, `stage_b.spec.shared_seed(spec, purpose)` derives the background and shared branch seeds from `spec.seed` only (`derive_effective_seed(spec.seed, {"purpose": ...}, "", 0)`), never from `run_id` or the flags. Runs without segments keep their old derivation, so old runs resume unchanged. A run pins `segments.json` (the exact template versions and hashes) and `left_out.json` (the red flags left out of chosen segments) in its directory; a resume with other templates or another left-out choice is refused.
- **Reproducibility (R97).** True-profile draws, activity, checks and export are deterministic; an episode is still its script plus a seed, now also with its pinned profiles.

### Check keys and the run gate (R96)

- **What a check runs.** Checks always run every approved detector over every approved template, each template alone and all of them mixed, in two parts. They are deterministic, with no retries (resampling until a detector is silent is not allowed).
  1. **Ordinary populations.** `size` customers per seed, generated as the background would be, run through every approved detector. A hit is `fires_on_ordinary`; a detector that cannot run is `detector_error`.
  2. **Positive replay.** Each approved card's committed positive is rebuilt in the sandbox with `inputs/normal_override.json`, a true profile from the segment. Clash kinds: `cites_ordinary` (the detector cites extra rows of ordinary activity on any account, not only the planted one), `replay_failed` (the positive can't be rebuilt), `positive_silent` (the detector no longer fires on it).
- **Replay contract.** The override applies to the first customer given a normal model, even when the script passes `rules=` explicitly (both committed positives do). That customer is the planted one; extra cited rows on any account count towards `cites_ordinary`.
- **Key.** `checks.check_key(detectors, templates, institution_version, institution_sha)` hashes every `(flag_id, card version, detector sha)`, every `(segment_id, version, sha)`, the institution profile and the generation rules version. Order does not matter. Results are stored by key.
- **Gate (`segment_run_gate`, `start_run`).** A run over chosen segments S needs the all-approved key settled (checked, not pending or failed) with no clash naming any segment in S.
  - Population clashes (`fires_on_ordinary`, and a `detector_error` in the population) block any run on the segments they name. A clash from the mixed population names every segment, so it blocks all runs; one from a segment alone does not block runs that leave that segment out.
  - Replay clashes (`cites_ordinary`, `replay_failed`, `positive_silent`, and a replay `detector_error`) block only runs that plant that card on the segment they name. A card the run leaves out (`left_out`) of every segment a replay clash names is not blocked by it; population clashes still block.
  - A changed approved detector, template or institution profile changes the key, so the old result no longer gates. Approving a card or template, saving the institution, and a card leaving approval (sent back by an edit, or deleted) each queue the check of the new combination.
- **Needs review.** A template an institution change breaks becomes `needs_review`. Once it is valid again under today's institution (for example, the change was undone), the same version can be approved again; the approval is audited as `segment_approved` with a note and queues the check.
- **`start_run(segment_ids=None)`** keeps the old default background for compatibility. The UI always passes a list, and an empty list is refused. `left_out` carries a "No" to a widening offer.

### Widening (R92, R92a; the middle path)

Planned red flags may be unapproved when a segment is drafted; they reach the drafting agent only as activity kinds. When a run needs activity a segment lacks, the run is refused with an offer rather than silently changing normal. Yes drafts a **new version** of that segment (job kind `segment_draft`, started by `widen_segment`, which is refused while a newer unapproved draft of that segment waits: approve it first); No leaves the flag out of that segment (`left_out`), and a flag left in no segment is refused with the reason. A widening draft may only add or broaden settings tied to the added kinds; changes that validation forces elsewhere are recorded in the draft's notes. The draft still needs approval in the app, and approving it changes the key, so the check runs again. A draft job that fails is shown once on the run form with its error and then cleared.
- **Feasibility stays in the segment.** In a slot with a segment, the feasibility probe's last resort skips the card's own defaults when it has code-valued dimensions and tries only the code values the segment supports (`allocate.segment_dimension`); if none builds, `FeasibilityError` is raised rather than building off-segment.
- **CLI runs.** `redflag-sim run --segments` records the spec with its segment refs (sorted by id, as the pipeline pins them), so the app lists the segments and can resume the run.

## Stage A implementation (`redflag_sim.stage_a`)

- `uv run redflag-sim app` starts the local app (see Local app). `uv run redflag-sim intake <file>` runs intake from the command line. `uv run redflag-sim stage-a cards/<flag_id> [--reuse-examples] [--detector-attempts 3] [--no-sweep]` runs `run_stage_a`. Work files go to `runtime/stage_a/<flag_id>/` (marked as scratch space; Stage A refuses to delete a non-empty directory without that marker). Outputs installed in the card directory are `examples/*.py`, `detector.sql` and `review.md`. A card that still fails after the last attempt is set to `needs_attention`.
- **Card updates are all-or-nothing.** Examples and detector are installed together at the end of a run. If an author call raises (e.g. an API error), the card directory is left unchanged. If the examples still have problems after the last example attempt, no detector is attempted, the previous examples and detector are kept, and only `status` (`needs_attention`) and `review.md` change. An attempt in which the detector author writes no `detector.sql` counts as a failed attempt and is reported back to it.
- **Example contract.** Each `examples/<name>.py` defines `EXPECTED` (`"fire"` or `"silent"`), `BREAKS` (`None` or a condition ID), `DESCRIPTION` and `build() -> World`. `positive.py` must fire and must tag evidence; `near_miss_<cond>.py` must be silent. Examples run in the sandbox and are exported like episodes.
- **Parameterized positive (R31).** `positive.py` also defines `DEFAULT_SETTINGS` (one key per variation dimension; `None` = the script's own choice) and `build(settings=None)`, which overrides the defaults, honours every setting exactly (including values outside the dimension's range), accepts `<dim>_start_time` / `<dim>_end_time` (`HH:MM`) for day spans, and passes the settings to `intervene(settings=)`. `run_example(script, out, settings=)` passes them through `settings.json`. `examples.realized_settings(card, run)` measures each dimension with a `measure` (falling back to the declared settings otherwise), and `settings_mismatches` reports requested ≠ realized; that is an example failure, never a detector failure.
- **Condition dependencies.** A condition may declare `depends_on` (earlier condition IDs) when it is defined on top of them, e.g. "at least 4 *out-of-area* deposits" depends on the out-of-area condition. The near-miss for a condition must keep every other condition true except its (transitive) dependents, which may also fail. Without this, filter-style conditions cannot be broken in isolation.
- **Pass rule.** The positive passes when the detector fires and its hits cite every evidence `txn_id`. A near-miss passes when the detector is silent. A detector error fails the example.
- **Variant sweep and card-derived oracle (R31).** Once the examples are clean, `sweep.plan_variants` lists settings for the parameterized positive: for each dimension linked to a parameter, values just inside, at and just outside the threshold (integers ±1, amounts and ratios ±0.01, day spans ±1 plus within-day timing extremes 08:00/17:00, where calendar days and rolling hours differ), range endpoints, every value of unlinked dimensions, and pairwise boundary combinations (capped at 20). When a day span is varied, count dimensions are pinned at their minimum so the span alone decides. `build_variants` replays `build(settings)` with the same seed in the sandbox and measures realized settings. `oracle.expected_verdict` computes the expected verdict as the conjunction of every linked parameter's predicate on the realized values. A `multiple_of` amount rule is also applied, unlinked, to every amount dimension a variant changes, using all measured amounts (`<dim>_values`). Amount thresholds are additionally stepped on that grid (e.g. $9,900 and $10,100 around $10,000), and at the edge of a near-round tolerance (just inside and just outside it); no model or detector is involved, and there is no second detector. `judge` then runs the detector on every variant. Three parties must agree:
  - realized ≠ requested (or the variant fails to run) → example problem, fed back to the example author before any detector attempt;
  - inside an approximate threshold's margin (`value ± margin`) → `within_margin`: either result is acceptable (R64). The oracle returns `expected = "either"` when no check fails outright and at least one is within its margin; the detector still runs, and an error there is still a failure. Approximate thresholds are probed just outside the margin on each side (`value ± (margin + step)`), never inside (range ends inside a margin are dropped, and within-day timing extremes are probed only for firm day limits). Firm thresholds keep exact boundaries, so `<` vs `<=` and calendar vs. rolling mistakes are still caught;
  - oracle undefined (a `days` parameter with no semantics whose two readings disagree) → edge question for the user; also a question when the semantics is set but not `confirmed` and the readings disagree (the verdict then follows the card);
  - a failed span check with more postings than the minimum count cannot be judged (a subset may fit) → `skipped`;
  - detector ≠ oracle → detector failure, reported to the detector author as the variant's settings and the parameter it probes, never data.

- **Checks that replace SQL review (R32, `stage_a.checks`).** Once every example passes, each attempt also runs:
  - *background silence*: the detector on five worlds of ordinary activity (`tools.background_worlds`, seeds `BACKGROUND_SEEDS`; six retail customers plus three small businesses on `DEFAULT_SMALL_BUSINESS_RULES`). Any hit fails. The author is told in how many worlds it fired and which parameter the cited transactions fail. That is found by measuring the cited transactions against the card, as the oracle does, never by passing on the data.
  - *no over-citation*: on the positive and on every passing fire variant, cited `txn_ids` must be evidence postings (rent or card spend in the window is a failure). When the extra transactions are kinds a condition's confirmed scope leaves out, the feedback names those kinds (e.g. card purchases, bills) and the scope, never the data.

  A detector attempt passes only when every example, every judged variant and both checks pass.
- **Scenarios and edge questions (R30).** When Stage A passes, `scenarios.select_scenarios` picks at most 8 scenarios: the positive, the passing variant nearest the threshold on each side for the first three linked parameters, and variants fixed during the run. Each has a one-line story, only the relevant rows (evidence plus cited), the deciding IDs (cited, or the probed evidence when silent) and the detector's verdict. `questions.edge_questions` asks one question per ambiguous parameter, using the variant's concrete times. Durations a person reads go through `cards.render.format_duration` / `format_days` (R66): days from 24 hours up ("7 days", "5 days and 15 hours"), hours only below a day. Calendar vs. rolling is explained as "counted by calendar date (Monday to Sunday is 7 days)" or "counted from the exact time (Monday 5 pm to the next Monday 5 pm)" (`SEMANTICS_WORDS`). Stored values and semantics are unchanged. Answers are pure functions (`answer_edge`, `answer_scenario`, `exclude_edge`) that return the edited card (version bumped, rerun needed) and an audit record. "Not sure" blocks approval until it is answered or the case is excluded from the variation range. A verdict disagreement becomes a permanent user example, `examples/user_<n>.json` (settings plus the user's verdict), which is replayed in every later sweep with the verdict enforced over the oracle. `run_stage_a(sweep=False)` (`--no-sweep`) skips the sweep for non-parameterized examples (developer use). `review.md` includes the sweep table.
- **Authors** run through an author backend (`redflag_sim.stage_a.backends`). Each author works in its own workspace containing only `card.yaml` and its own output, never the card directory. Code runs only through two tools (`redflag_sim.stage_a.tools`): `run_example <name>` for the example author, and `check_detector` for the detector author, which runs `detector.sql` on a background world of ordinary activity. Everything the tools read or write stays inside the workspace (`.runs/`, `.background/`, `.scratch/`). Tool errors are returned to the model rather than aborting the run.
  - **`deepagents` (default):** a Deep Agent (`create_deep_agent`) with a `FilesystemBackend(virtual_mode=True)` rooted at the workspace and the tools as LangChain tools. The model is any LangChain chat model, built from `REDFLAG_SIM_MODEL` (`provider:model`, default `openai:gpt-6.1-sol`; a bare name means OpenAI) with `init_chat_model`. OpenAI models use the Responses API, which reasoning models need for tool calls. Keys come from each provider's environment variable. Providers beyond OpenAI and Anthropic are optional extras (`google`, `ollama`). Calls are bounded by an agent recursion limit and a per-request timeout and retries.
    - *Isolation:* the agent's own file tools cannot leave the workspace, and the detector author writes only SQL. The example author's scripts, and every detector, run under the OS sandbox (see Sandbox), so a misbehaving script cannot read a card's `detector.sql`, another run's answer key or anything else under `$HOME`.
  - **`codex` (opt-in, OpenAI models only):** `codex exec -m <model> -C <workspace> --ephemeral --skip-git-repo-check --ignore-user-config -o <reply>`, with the prompt on stdin and `OPENAI_API_KEY` removed from the environment (Codex uses the local `codex login`). Tools are shell commands: `<venv python> -m redflag_sim.stage_a.tools run-example|check-detector`. A Codex permission profile (`-c default_permissions="redflag_author"`, extending `:workspace`) denies reads under `$HOME` except the workspace (write), the package source, the venv and the base Python (read), and turns the network off. So no author, or script it runs, can read the other author's workspace, `cards/`, `.git`, `.env`, saved sessions or agent transcripts. This is verified with `codex sandbox` against the backend's exact settings. Each call has a 30-minute wall-clock limit, and a non-zero exit raises, which leaves the card untouched.
  - Choose with `REDFLAG_SIM_BACKEND=deepagents|codex` or `redflag-sim stage-a --backend`.
- **Failure feedback** to the detector author is the example name, expected vs actual outcome, the condition the near-miss targets and an error message if there was one. It never includes example contents.
- `review.md` lists the conditions, a pass/fail table, each near-miss's transaction diff against the positive (which should be confined to the intervention window), the detector source and the attempt history.

## Stage B implementation (`redflag_sim.stage_b`)

Units 1–6 of Plan 2026-11-11-001 are built: planning, the episode contract, acceptance, the generator loop, combining with the final check, and the run pipeline with its bundle and report. Unit 7 is the ground truth for self-evaluation (`ground_truth`); the scorer is deferred until there is a real system to score. Unit 8, the app pages, is built: runs are started on the Create test data page and read on the Results page (see Local app).

- **Run spec and slots (`spec`).** `RunSpec(run_id, flag_ids, n_episodes, period_start, period_end, seed, k=None, max_flags=2, min_multi=2, background_size=20, history_months=6)`; `k` defaults to `max(1, floor(N·max_flags/targets))`, capped at 3. A `Slot` has its `SlotFlag`s (flag id, settings, window, strata), `arrangement` (`single | same_customer | linked`), `timing` (`single | sequential | concurrent`), `history_start`, `period_end`, `seed` (per slot, `derive_effective_seed`), `branch_seed` (one per run) and `min_gap_days`. `Allocation` holds the slots and the named `Relaxation`s (`left_out`, `under_placed`, `multi_flag`, `infeasible_stratum`, `infeasible_settings`, `implied_co_occurrence`, `not_offered`, `not_available`). All round-trip through JSON.
- **Allocator (`allocate.allocate`, pure).** A `FlagProfile` is a card plus its positive example's `(intervention name, replaced rule)` pairs (`feasibility.flag_profile` reads them from the built world). Flags are placed round by round, preferring empty slots; a flag joins a slot only if some arrangement and timing passes `check_conflicts` on interventions shaped like the profiles. Then single slots get a second flag until `min_multi` are multi-flag. Multi-flag slots alternate `same_customer`/`linked` and, where allowed, `concurrent`/`sequential`. `concurrent` needs `check_conflicts` to pass on overlapping windows and the cards' measured codes to be disjoint (a measure without a code filter reads every code), so structuring plus funnel is always sequential. Sequential windows are separated by at least the longer card's window (its `days` thresholds summed: funnel 30 + 7). Each flag window is long enough for any setting in range, plus 2 days. Settings are drawn per flag and dimension from as many strata as the flag has placements, over `usable_range`: the dimension's range without each approximate threshold's margin band (kept clear by the match tolerance plus one step, on the firing side), so no slot asks for an unlabellable setting (R64). Windows are spread across the period, each after `history_months` of history.
- **Feasibility probe (`feasibility`).** `PositiveProbe` builds the card's positive with a settings vector in the sandbox, measures it with the conditions' scopes, then applies `slot_mismatches` and `expected_verdict` (an `"either"` verdict, inside a margin, is infeasible). Given the other approved detectors (pipeline side only), it also runs each on the built positive: one whose hits cite only the flag's own evidence is *implied* by those settings (funnel deposits that also look structured). `probe_flag` prefers an in-strata vector that implies nothing; if every feasible one does, it keeps the first with an `implied_co_occurrence` relaxation. `probe_allocation` resamples a failing vector in its strata (`bound`, default 5), then over the full ranges (an `infeasible_stratum` relaxation), then falls back to the example's defaults `{}` (`infeasible_settings`). If even the defaults fail, it raises `FeasibilityError`.
- **Episode script contract (`episode`).** Like a parameterized positive: `SEED` (the slot seed), `BRANCH_SEED`, `build(settings=None) -> World` with `World(seed=SEED, branch_seed=BRANCH_SEED)`, and one or more `intervene(..., evidence="<flag id>", settings=...)`. The slot's dates and settings are written into the script. `run_build` runs it under `sandbox.run_script` with `_episode_driver.py`, whose run root holds only the script and the driver; the meta records the seeds and each intervention's name, replaced rule, tag, owner and window.
- **`run_episode` (`episode.check_episode`).** It reads only the exported CSVs plus the build meta. Per flag, it measures the rows tagged with that flag's id and checks: missing or extra tags; requested vs realized settings (`slot_mismatches`: exact, except an amount, which allows `AMOUNT_SPREAD` = 10% either side so evidence amounts are not identical to the cent); the *clean window* (`count`, `amount` and `span_days` measures with a code filter are re-measured over every row on **all accounts of the evidence customers** inside the flag's window and must match; a `debit_credit_ratio` whose condition has a scope is re-measured as the tagged credits against every scoped debit in the window and must match, while an unscoped one is recorded both ways and never failed); the oracle, phrased as condition text, with an undefined verdict asking for "an unambiguous setting" and an `"either"` verdict (inside a margin) asking to move clearly past the threshold; the window; and mechanical times (`world.realism.mechanical_times`: per code, at least 4 tagged postings all at the same time of day, all at the same minute past the hour, at consecutive minutes past the hour, or each the same step from the last, which is what times computed from a loop index look like; drawn times trip it about once in 10,000). Every Stage B measure goes through `episode.measured(card)`, i.e. `Card.measure_for`, so Stage B counts the same transactions as Stage A and the detector author. Per episode, it checks the seeds, history (every customer's activity starts by `history_start` plus 31 days, none before it and none after `period_end`), arrangement (`same_customer`: one customer; `linked`: several customers in one component of the transfer graph) and timing (`sequential`: no overlap and the gap holds; `concurrent`: windows overlap). It never runs a detector.
- **Tools (`stage_b.tools`).** The generator workspace holds `slot.json`, `cards/<flag>.yaml`, `feedback.md` and `episode.py`. `run_episode` is a LangChain tool on Deep Agents, and `python -m redflag_sim.stage_b.tools run-episode` on Codex (`backends.TOOL_MODULES`). Tests plant a sentinel `detector.sql` and verify on both paths that the script cannot open it under Seatbelt and that it never reaches the tool's output.
- **Acceptance (`accept.accept_episode`).** It runs every approved detector (`ApprovedDetector`, from `list_approved_cards`) once on an `observable/`-only copy, and applies the six-part rule per targeted flag:
  1. tags complete;
  2. settings match;
  3. settings clean;
  4. the oracle says fire on the tagged rows *and* on the intended detector's cited rows;
  5. the hits cite every tagged transaction, with at most `OVERCITATION_SHARE` (0.5) × tagged extra;
  6. no other detector fires.

  Hits that touch none of a flag's tagged rows are *off-target* (e.g. history), unless they cite only the slot's evidence (`implied`: another slot flag's activity also meets this card). When extra untagged rows are cited, the dimensions measured on the cited rows must still match the slot (`slot_mismatches`), so the answer key never records a pattern different from what the detector saw. Outcomes:
  - `accepted`, with `Label`s that carry Jaccard(tagged, cited);
  - `repairable`;
  - `masked`: the targets pass but another detector fires. When its hits cite only tagged evidence the co-occurrence is implied by the slot and masked from the first attempt, never sent as feedback; otherwise it is masked only on the last attempt. Either way that flag is an unverified co-occurrence, not a label;
  - `quarantined`: the oracle says fire, the intended detector is silent and no off-target hit explains it, for the second time (the first time is repairable, with neutral feedback listing the card's conditions);
  - `failed`.

  A detector that cannot run fails the slot and is reported in `AcceptResult.detector_errors`, a card problem that counts towards review. `cards_needing_review` flags a card quarantined (or erroring) in 2+ slots. Feedback comes from a fixed vocabulary plus card text; `record` holds the internal detail.
- **Generator (`generator.generate_episode`).** At most 3 attempts per slot, each one agent turn (`prompts/generator.md` plus the world API) through the Stage A author backends. Before each attempt, stray files are removed (only `slot.json`, the slot's cards, `episode.py` and `feedback.md` stay). After the turn, the script is copied to `run_dir` (outside the workspace) and built and accepted there, so detectors run once per attempt, never per tool call. The acceptance feedback goes into the next attempt's message and `feedback.md`. The message ends with the generator fragments of the slot flags' playbooks (`compose(tags).generator_guidance()`; nothing for untagged cards). An attempt with no `episode.py` fails without any detector run. The result is a `SlotOutcome`: accepted, masked, quarantined or failed, with the attempt history and the accepted script.

- **Background (`background`).** `BackgroundProvider.populate(world, size=, start=, end=)` adds ordinary customers (no interventions, no evidence). `DefaultBackground`: retail customers plus one small business in three (`DEFAULT_SMALL_BUSINESS_RULES`), onboarded before `start`. In Stage B (`varied=True`, the `build_background` default) each customer's onboarding date (45–1,500 days before `start`), opening date, opening balance and occupation are named draws, so background customers don't share one fingerprint; Stage A passes the fixed variant. `build_background` builds one world in the trusted parent under the run's profile and branch seed, so its branch table is the episodes'. Stage A's `background_worlds` calls the same provider (9 customers, February–July 2025). Small businesses take in about $3,000 a month more than they pay out (`DEFAULT_SMALL_BUSINESS_RULES`): with zero drift, a year of ordinary months overdrew about 1 business account in 120, failing about 1 run in 20 at the background step. The type coverage plan's populations plug in behind the protocol.
- **Combine and final check (`combine`).** `combine(sources, out_dir, tags=)` unions the observable tables of each accepted episode's world and the background (`Source(name, world_dir)`): no ID remapping and no date shifting. It refuses (`CombineError`) an ID in two sources, a foreign key that doesn't resolve, a different branch table, and any red flag id or evidence tag in an observable value. Customers and accounts are sorted by ID and transactions by `(ts, txn_id)`, so row order says nothing about which customers are an episode's subjects, and the same sources give byte-identical CSVs. `cut` restricts the tables to an episode's customers plus `background_sample` (5–10 background customers, drawn from the run seed per slot). `final_check` runs every approved detector on the combined data and on each cut. A hit is explained only when all its rows belong to one episode that has that flag as a label or a masked flag; a hit on background customers is a *new hit*, one spanning two episodes is *interference*, and a label whose evidence is no longer covered (`covers_evidence`) is a *lost hit*. Any of these fails the run.
- **Run pipeline (`pipeline.run_stage_b`).** `run_stage_b(spec, approved, author, run_dir, institution=, planner=plan_run, generate=generate_episode, ...)`. The profile is resolved once and passed to every build (`generate_episode(..., institution=)`, `run_episode(..., institution=)`, the probe, the background). The guard refuses cards that aren't approved or whose detector hash no longer matches, and leaves out approved cards the institution can't run (`not_available`, from `unavailable=Service.unrunnable_cards()`, since `list_approved_cards` drops them). Only once the guard passes are `spec.json`, `institution.json` and `cards.json` pinned in the run directory: a rerun with a different spec, profile or card set is refused. The generator's workspace gets the run's profile (`institution.json`), which its own `run_episode` checks use on both backends. `allocation.json` and each finished slot's `slots/<slot_id>/outcome.json` (a `SlotRecord`, with the accepted script and world copied next to it) are persisted, so a rerun skips finished slots. Failed and quarantined slots leave the run *short*. Card hashes are re-checked before every slot (a change stops the slot loop, so no more model calls are spent) and again at the end; a final-check problem or a changed card makes the run *failed*: `report.md` is written to the run directory and no bundle is. Run state is written atomically (temp file, then rename). A rerun removes the previous `bundle/` and `report.md` first. `run.json` is written last. The developer command `redflag-sim run <spec.json>` uses the app's guards (a confirmed institution, `list_approved_cards`) and the configured backend, and refuses a `--run-dir` outside the home folder (the sandboxes deny model code reads there, and run directories hold answer files and detector results).
- **Bundle (`bundle`, format version 1).** `observable/` (the four tables plus `data_dictionary.md`, generated from `export.COLUMNS` and `bundle.DESCRIPTIONS`); `investigator/<episode_id>/` (the cut plus `candidates.md`: every approved card's statement under a neutral id `C01`…, ordered from the run seed); `answer/` (`ground_truth.csv` and `HOW_TO_EVALUATE.md`, for people scoring their own monitoring system or investigator: one row per episode and red flag with plain names, IDs, evidence, dates, `alerts_count_until` = window end + 30 days and a `label` / `masked (don't score)` status, plus the matching rules and a worked example; `answer_key.csv`, `masked.csv`, `episodes.csv` with arrangement, timing, script and seeds, `evidence.csv` by episode, `candidates.csv` mapping candidate ids to flag ids, `institution.json`); `scripts/<episode_id>.py`; `manifest.json` (format version, status, run spec, each card's version, detector and card hashes, package version, institution version and hash, profile set, model, backend, branch and background seeds); `report.md` (coverage per flag, arrangements, relaxations, masked flags, quarantined and failed slots, cards needing review, final check, background, institution profile). Episode ids are `episode_<slot index + 1>`.

## Local app (R27, R30, R34, R35)

The primary surface for non-technical users. Streamlit pages call a plain-Python service layer, `redflag_sim.app.service.Service`, in-process; there is no HTTP API in v1.

- **Storage.** Card content lives in `<home>/workspace/cards/<id>/` (`card.yaml`, examples, `detector.sql`, `review.md`). Workflow state lives in `<home>/app.sqlite`: cards (state, versions, detector hash at the Stage A pass and at approval), submissions, intake items, jobs, Stage A summaries per card version, answers per card version, audit, settings. `home` is the platform data dir (`~/Library/Application Support/redflag-sim`, or `REDFLAG_SIM_APP_HOME`); the OS sandbox denies it to model-written code.
- **State machine (`app.state`)** is the only writer of a card's state, and the `status:` line in `card.yaml` mirrors it:

  ```
  draft ──confirm_meaning──► meaning_approved ──stage_a_passed──► behavior_review ──approve──► approved
                                │ stage_a_failed → needs_attention (rerun allowed)
  any edit after draft (parameter, edge answer, user example, range change) → meaning_approved, version + 1
  ```
  `run_stage_a(..., passed_status="behavior_review")` is used by the app. The developer CLI still writes `conditions_approved`.
- **Open meaning questions (R62, R63).** While `cards.unanswered` is non-empty (an older card without a scope or a firm/approximate choice), `confirm_meaning` and `start_stage_a` are refused and `approval_blockers` lists them. Meaning asks them: a plain checklist of transaction kinds per aggregate condition (or "the same transactions as condition N"), and "Is 80% a firm line, or roughly 80%?" with "How close is close enough?" and a suggested value. Answers are ordinary edits (`set_scope`, `edit_param(precision=, margin=)`) through the state machine. An approved card stays approved, and in `list_approved_cards`, until it is edited.
- **Answer order, warning and carry-over (R65).** In review, edge questions come first (`common.next_page`; Edge questions precede Review examples in the navigation). `answer_edge` and `exclude_edge` raise `ChangeNeedsConfirmation` ("This answer changes what the red flag means, so the check will run again.") when the answer would change the card, unless `confirm_change=True`; the Edge page shows that sentence with a confirm button. When a check passes on version n, `_carry_over` gives each scenario whose `settings` and `expected` equal one the user agreed with on an earlier version an `agree` answer on version n (`carried_from` in the record; one `answers_carried_over` audit row). A later "disagree" or "not sure" on the same scenario stops the carry-over.
- **Approval** exists only as `service.approve(session, card_id)`, called by the Streamlit Approve button. `session` must come from `open_session(token, headers)` on the same service instance: the launch token must match (constant time), and `Host`/`Origin` must name 127.0.0.1 or localhost on the app's port. Approval is refused while a job runs, while any scenario answer is "disagree", unless Stage A passed on the current version, if `detector.sql` changed since that pass, while any scenario is unanswered or "not sure", and while any edge question is unresolved. It writes an audit record: card version, detector SHA-256, answers, sweep and check summaries, model, OS user, time.
- **Delete / start over.** `service.delete_card(session, card_id)` (refused while a job runs) removes the card directory, its Stage A results, answers, audit rows, jobs, run directories and Triage entry, and writes one `deleted` audit row (who, when, version, previous state, whether it had been approved). `delete_intake_item` removes a Triage entry and its card, if any. An approved card that is deleted disappears from `list_approved_cards`.
- **Stage B runs (`Service.start_run`, Create test data and Results pages).** A `runs` table holds `run_id` (`run_<UTC timestamp>_<4 hex>`, which says nothing about the red flags), the `RunSpec` JSON (the seed is drawn by the service), `run_dir` (`<home>/runs/stage_b_<run_id>`), the latest `job_id`, `status` (`queued`, `running`, `complete`, `short`, `failed`, `stopped`), a plain-words `summary` (episodes made out of planned, relaxations, episodes that could not be made, masked flags, cards needing review, problems, `message`) and times. `runnable_cards()` is `list_approved_cards` minus `unrunnable_cards`. `start_run(session, flag_ids=, n_episodes=, period_start=, period_end=, max_flags=2)` is refused without a session, before the institution is confirmed, while another `stage_b` job is queued or running (one run at a time), for no cards, more than `MAX_EPISODES` (25), a reversed period, a period with less than about a month left after `HISTORY_MONTHS` (6) of history (`MIN_PERIOD_MONTHS` = 7; the form defaults to the twelve full months before today, `default_period`), `max_flags` outside 1–3, and any card that isn't runnable now; a refusal creates no row and no job. The `stage_b` job calls `pipeline.run_stage_b` under the job's institution snapshot, with `list_approved_cards` re-read and `unavailable=unrunnable_cards()`, so a detector changed after the form is refused by the pipeline guard. A `RunError` makes the run `failed` with its plain message. An `AllocationError` makes it `failed` with `summary.resumable = false` (resuming can't help: no Resume button, and `resume_run` refuses). A `BackendError`, or any exception from a model provider package (`MODEL_PROVIDER_PACKAGES`: openai, anthropic, httpx, ...; also `ConnectionError` and `TimeoutError`), makes it `stopped`. A queued or running run whose job failed outside the pipeline (`jobs.recover` after a crash, or the worker closed) reads `stopped` ("Finished episodes are kept; resume to finish the rest."). `resume_run` queues a new job on the same run directory, only for `failed` or `stopped` runs, and is refused when the run was pinned under a different institution profile ("Start a new run instead"). `estimate_run(n)` is `estimate("stage_b", units=n)`, measured per episode from finished first jobs (not resumptions). `redflag-sim run` records its run in the same table (no job), so the app lists CLI runs. Audit rows use the run id: `run_started`, `run_resumed`, `run_finished` (with status) and `run_downloaded` (kind only).
- **Customer segments (`app.segments_service`, `app.errors`, the "Customer segments" page).** `SegmentsMixin` in `segments_service.py` adds the segment methods to `Service`: suggest, draft, adjust (within the institution's limits), questions ("ask me more"), approve, widen, checks and their state, clashes, and `segment_run_gate`. `app/errors.py` holds `AppError`, `NotAllowed` and `Session`, split out so both service modules share them. A draft is a job (`segment_draft`); approval is in-app only, like cards, and the page shows the check's state (pending, failed and passed differ from "no clash found"). The Create test data page chooses segments and shows widening offers (`app/ui/widening.py`). An institution change flags approved templates it can no longer serve for review (R96a).
- **Downloads (`app.downloads`).** `zip_folder(bundle_dir, kind)` is pure and deterministic (sorted entries, fixed timestamps and permissions). `monitoring` holds `observable/` only; `investigator` holds `investigator/` only; `answer` holds `answer/`, `scripts/`, `manifest.json` and `report.md`, because the manifest names the targeted red flags, the scripts build them and the report describes them. `run_download(session, run_id, kind, confirmed=)` refuses `answer` without `confirmed=True`; the Results page shows that button only after a checkbox ("I understand this file shows which customers have which red flags…"). There is no scoring or alert upload in the app: `answer/HOW_TO_EVALUATE.md` explains how to score against `ground_truth.csv`.
- **Run guard.** `service.list_approved_cards()` (for Stage B) returns only approved cards whose `card.yaml` version is the approved version, whose `detector.sql` hash still matches the approved hash, and which the institution profile can run (R80).
- **Institution first (R78, R81, R82).** The "Your institution" page comes first: an offered switch per type with plain names (always-offered types locked), a limits table (types × individual/business × per day/per transaction, blank for no cap), teller days and hours, the settings in plain words, and the approved cards a change would make unrunnable, shown before saving. `save_institution` writes `version + 1` and audits `card_id="institution"`, `institution_saved` with the old and new values; it is refused while any job is queued or running and when nothing changed. Until "Use these settings" (`confirm_institution`, which saves the defaults if nothing is saved), Home shows it as step 1 and `start_stage_a` is refused ("Set up the institution first."). A corrupt `institution.yaml` raises `ProfileError` with the field; Home, Meaning and the Institution page show it with a link to fix it, and jobs fail closed. "Start again from the defaults" (`reset_institution`, refused while a job runs) saves the defaults as the next version and audits `institution_reset`; versions never repeat (a counter in the settings table survives a missing file).
- **Jobs (`app.jobs`).** Intake, re-authoring after a triage override, re-routing, Stage A and Stage B runs (`stage_b`) run as jobs. A separate worker process (`python -m redflag_sim.app.worker`) runs one job at a time, writes progress to SQLite and records token usage. At start, jobs whose worker PID is gone are marked failed (a live worker's job is left alone), and `finish` only updates a job that is still `running`. The worker survives database errors (with backoff), marks its job failed when stopped, and is restarted by the launcher if it exits. Stage A runs with `app_managed=True`: the pipeline skips its YAML status gate, never writes `status:`, and computes scenarios and questions before installing files. The app writes state to SQLite, then mirrors it to YAML. Jobs set `REDFLAG_SIM_UNTRUSTED=1`, so the sandbox runner refuses guard mode. Card edits are refused while a job for that card is queued or running. Examples are reused unless a parameter value changed since the last check.
- **Keys (`app.keys`)** live in the macOS Keychain via `keyring` (service `redflag-sim`, one entry per provider env var). The app can only set or replace them and ask whether one is set. They go into the worker's environment only; they never appear in pages, settings views, logs or the database.
- **Estimates (`app.estimate`)** are shown before each job: tokens from earlier runs of that kind and model (else conservative defaults), times the user-editable price table. With no price the cost is "unknown"; it is never guessed.
- **Launcher (`app.launcher`, `uv run redflag-sim app`; CLI launch only for v1).** On first use, if no API key is stored for the configured model's provider and stdin is a terminal, it asks for one (hidden input) and saves it to the Keychain. If an instance for the data dir is alive (`<home>/app.json`, health check), the launcher opens it instead of starting another. Otherwise it:
  1. picks a free port on 127.0.0.1 and a new token;
  2. writes `<home>/.streamlit/config.toml`, and passes the same flags on the command line: address 127.0.0.1, headless, `enableXsrfProtection` and `enableCORS` on, `browser.gatherUsageStats = false`, 25 MB uploads, no file watcher, no error details;
  3. recovers crashed jobs, then starts the worker with the Keychain keys;
  4. starts Streamlit with the token, port and home in its environment (but no model keys);
     Streamlit's and the worker's output (including page tracebacks, which the pages hide) goes both to the Terminal and to `<home>/logs/app.log` (0700 directory; the previous launch is kept as `app.log.1`);
  5. opens `http://127.0.0.1:<port>/?token=<token>`.

  An exclusive lock on `<home>/app.lock`, held for the launcher's lifetime, makes the app single-instance: a second launch waits for the first one's URL and opens it. The token stays in the address bar across pages, so a reload keeps the session. SIGHUP (closing the Terminal window) and SIGTERM stop Streamlit and the worker.
- **Evidence pack (`app.evidence_pack`):** a zip of card.yaml (without the internal `tags` and `playbooks`, R40: `user_card_text`), detector.sql, its SHA-256, the Stage A summary (sweep, checks, scenarios, questions), answers, audit and review.md.

## Sandbox (R33)

`redflag_sim.sandbox.run_script` runs every model-written script and detector as `python -I` in a fresh run root, with a minimal environment (no API keys) and the import guard. On macOS it runs under `sandbox-exec` with a profile generated per run (`sandbox.seatbelt.profile`):

- `allow default`, then deny all network
- deny executing any program except the Python interpreter itself, `lsopen` (opening URLs or documents through LaunchServices, which would reach the network via another app), Apple events, and mach lookups of the Keychain/security, LaunchServices and pasteboard services
- deny all file writes except under the run root (and `/dev/null`-style devices)
- deny reads under `$HOME` and the user's temp dir, then re-allow reads of the run root, the virtual environment, the base Python and the installed package; Seatbelt matches resolved paths, and the last matching rule wins

After each run, symlinks the script created anywhere in its root are deleted and the run fails, so the unsandboxed parent never follows one. Symlinked inputs are refused. If the caller is interrupted (e.g. the worker is stopped), the sandboxed process group is killed. Modes are set with `REDFLAG_SIM_SANDBOX`. `seatbelt` (alias `os`) is the default on macOS. `guard` is the import guard only, a developer opt-in for our own prompts. The runner **fails closed**: if `sandbox-exec` is missing or cannot apply a profile, it raises `SandboxUnavailable` instead of degrading. It also refuses `guard` while `REDFLAG_SIM_UNTRUSTED=1`, which the app's job worker sets whenever pasted or uploaded text is involved. `sandbox-exec` is deprecated by Apple but still shipped and used (e.g. by Codex); a container or VM runner can be plugged in behind the same function later. Cloud sandboxes are ruled out: institution data would leave the machine.

## Routing evaluation and backends (`intake.evaluate`, `intake.jev`)

- **Evaluation.** `tests/fixtures/routing/labelled_flags.yaml` holds 55 user-confirmed statements (FFIEC and FinCEN) with a primary tag, required tags and acceptable tags. `redflag-sim eval-routing --router model|jev|both` (live, opt-in, never in pytest) scores primary accuracy, the missed-type rate (a required tag missing, once per statement), the Brier score over required tags, a reliability table and per-tag counts, and writes `runtime/eval/routing-<date>.md`. Targets: primary ≥ 85%, missed < 5%.
- **Jev.** `POST https://api.typesafe.ai/v1/systemone` (TypeSafe's API reference), model pinned to `jev-1.14.0` (`REDFLAG_SIM_JEV_MODEL`), key `JEV_API_KEY`. One Choice question for the primary and one Noul question per tag; each tag's probability is its Noul answer, secondaries below `SECONDARY_MIN` dropped. The request's `state` is only the statement and its citation. Confident routes get a fixed reason per tag (`routing.FIXED_REASONS`); unsure ones (primary p < 0.6 or p(8) ≥ 0.5) get a short model-written reason, which explains and never decides. The two answers must agree: a primary whose own Noul is below `SECONDARY_MIN`, or another tag's Noul above the primary's by more than `SECONDARY_MIN`, is inconsistent. The URL must be https and redirects are refused (the key is never forwarded). A missing key, transport error, malformed or inconsistent answer raises `JevError`, and `FallbackRouter` asks the model router and records why; the key is scrubbed from every message.
- **Default.** Jev becomes the default only if it meets the targets *and* calibrates better on the same set. It did not on 2026-11-12 (see plan 2026-11-11-002), so `routing_backend` defaults to `model`. Its key is listed in `app.keys.PROVIDERS` (so the worker gets it) but in `keys.INTERNAL`, so the Settings page never names it.

## Playbooks (`redflag_sim.playbooks`, R52, R55, R56)

- One directory per tag: `playbook.yaml` (tables and fields, timeframe phases, question templates, display kind) plus `card_author.md`, `example_author.md`, `detector_author.md`, `generator.md`. Only `1A` exists so far.
- `compose(tags)` (primary first; tags without a playbook skipped; `8` never composed) merges questions by key (first wins), takes the longest weeks per phase and orders displays primary first. A playbook's version is a hash of every non-hidden file in its directory (a stray `.DS_Store` does not change it).
- Each message builder appends only its own role's fragments via one accessor per role (`card_author_guidance`, `example_author_guidance`, `detector_author_guidance`, `generator_guidance`); there is no all-fragments accessor. A card without tags gets byte-identical messages (golden test).
- Cards carry optional `tags`, `playbooks` (tag → version) and `timeframe` (phases in weeks), written only when set.
- **Re-routing (R55).** `service.reroute(session, card_id, meaning)` runs a `reroute` job: the router runs on the new meaning, the card's tags, playbook versions and timeframe are updated (an edit: version + 1), and questions of newly added playbooks are listed as unanswered (`service.unanswered_questions`). Their text is part of `service.unanswered`, so they show on Meaning and block confirming the meaning, running the check and approval (`approval_blockers`) like any open question. The audit records a `rerouted` event.

## Isolation rules

- The detector author sees the card only, never generated episodes.
- The example author sees the card only, never the detector code.
- The generator sees cards and detector *results*, never detector code. Results reach it only after its turn ends, once per attempt, as fixed-vocabulary feedback in card language (no detector text, file names or hashes). Its own tool, `run_episode`, never runs a detector, and its workspace holds no detector file.
- Each role gets only its own playbook fragments; detector fragments are general to the type and never carry example or generator hints.
- Only red flag statements and citations are sent to the opt-in routing service; never card contents, profile values or answers.
- The institution profile reaches example authors and the generator only (prompts, and the sandbox input of their builds); never detector authors, detectors, cards or observable CSVs.
- The segment drafting agent (`segments.author`, R86) receives the fixed vocabulary, the institution profile and activity kinds computed by code (for example "cash deposits, foreign wires") for planned red flags. It never sees cards, their text, thresholds or detectors. Every turn (suggest, draft, repair, questions) runs in a fresh, empty workspace, so nothing from an earlier turn reaches it. Draft payloads and notes carry kinds only.
- True profiles reach the generator only as the slot's pinned `inputs/profiles.json` (by index); detector authors, detectors and observable CSVs never see them.
- Evidence tags exist only in the answer key, never in the observable CSVs.

## Reproducibility

- An episode is its saved script plus a seed derived from `seeding.derive_effective_seed`, built under an institution profile. Rerunning the script with the same seed and profile yields identical CSVs; each build's `answer/institution.json` holds the full profile it was built under (version and hash too), so hand edits that skipped a version bump still reproduce. A Stage B run is reproduced by its scripts + seeds + package version + institution profile + profile-set hash, all recorded in the bundle's `manifest.json` and `answer/episodes.csv`.
- Named draws make results stable under edits: changing one intervention changes only the transactions it governs.
- Cards and detectors are versioned, and the answer key records which versions validated each episode.

## Technology

- Python 3.13, managed with `uv`
- LangChain Deep Agents (filesystem plus our sandbox tools) as the model-agnostic author harness; the Codex CLI as an opt-in backend
- DuckDB for detectors, pandas for export, networkx for graph detectors, Faker for names
- Any LangChain chat model via `REDFLAG_SIM_MODEL` (`provider:model`, default `openai:gpt-6.1-sol`); the Codex backend serves OpenAI models through a local Codex login
