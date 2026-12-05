---
title: "feat: World core and Stage A detector prototype"
type: feat
status: completed
date: 2026-09-30
origin: docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md
---

# feat: World core and Stage A detector prototype

## Overview

Build the deterministic world core and the Stage A pipeline (card → examples → detector → review report) for two real red flags. This tests the riskiest assumption first: that a frontier model, given approved conditions, writes detectors that pass mechanically derived near-miss tests. Stage B (generator agent, episodes, answer key, scoring) is a follow-up plan that builds on this slice.

## Problem Frame

See the origin document. The previous four-agent pipeline is archived. Its tool library is superseded because frontier models write pattern and detection logic directly. What must be deterministic is the world (balances, ordering, schema, leak-free export) and the harness that runs and validates detectors.

## Requirements Trace

- R1, R2. Card schema with conditions, required fields and variation dimensions; approval status
- R3. Sandboxed detector over DuckDB returning `Hit`s with evidence
- R4. Positive and per-condition near-miss examples, written apart from the detector
- R5. Review report to support human sign-off; frozen, versioned detectors
- R7, R8. World core with KYC, accounts, opening balances, history, invariants
- R25, R26. Normal model plus interventions; named draws and counterfactual replay
- R11. Script + seed reproducibility
- R12. Observable CSV layout (examples are exported in it)

## Scope Boundaries

- No generator agent, multi-flag episodes, answer key or scorer. These belong to the Stage B plan.
- No institution-specific calibration.
- Two cards only: `rf_cash_structuring` and `rf_funnel_account` (FinCEN FIN-2014-A005).

## Context & Research

### Relevant Code and Patterns

- `src/tools/seeding.py`: keep. It has the seed derivation used for script + seed reproducibility. Move it into the new package.
- `tests/tools/test_seeding.py`: keep and move alongside.
- All other `src/` modules and their tests are superseded (Unit 0).
- `docs/archive/red_flag_data_model.md`: useful field ideas (Persona, Jurisdiction) for the customer/account columns. Historical only.

### External References

- FinCEN Advisory FIN-2014-A005 (funnel accounts); 31 CFR 1010.311 / 1010.314 (CTR threshold and structuring)
- LangChain Deep Agents docs (fetch via context7 during Unit 7)

## Key Technical Decisions

- **Package `src/redflag_sim/`**, installed by `uv` as a proper package (replaces the `src.` import hack in `tests/conftest.py`).
- **DuckDB in memory per detector run**: CSVs are loaded as `customers`, `accounts`, `transactions`, and the detector gets a connection.
- **Sandbox v1 = subprocess**: `python -I` with a wall-clock timeout, a scratch working directory, read-only inputs, and an import allowlist (duckdb, pandas, numpy, networkx, stdlib) enforced by a small import hook. Good enough for model-written code on a dev machine. Revisit before running untrusted inputs.
- **Examples are scripts against the world core**: the example author writes Python that uses `World`, not raw CSV. Examples therefore inherit the invariants and are reproducible like episodes.
- **Normal model plus interventions, with named draws (R25–R26)**: a lightweight structural-causal-model framing. Normal behavior is a set of rules, a red flag is an intervention, and named draws make counterfactual replay exact. This is built into the world core from the start because adding it later would mean rewriting the randomness and its determinism tests. Plan 001 ships generic rules only.
- **The detector author gets only the card plus the failing example's name and the condition it targets.** It never gets example contents beyond what a failure message says. This keeps detector and examples separate (the isolation rules in `docs/architecture.md`).

## Open Questions

### Resolved During Planning

- Graph vs tables: tables are canonical; networkx graphs are built inside detectors when needed.
- Who writes near-misses: an LLM call separate from the detector author, one per condition. Mechanical mutation is a possible later optimization.

### Resolved During Implementation

- Transaction codes: the 15 listed below, in `redflag_sim/world/codes.py`. Teller cash is the only branch channel.
- Sandbox for Deep Agents: we use our subprocess runner, not a Deep Agents sandbox backend. It is exposed as narrow tools (`run_example`, `check_detector`) rather than a shell `execute`.
- Author filesystems: each author gets its own virtual-mode workspace instead of the card directory. Scoping the detector author to the card directory would let it read `examples/`, which breaks isolation. The pipeline copies outputs into the card directory.
- Geography: the observable export gained `branches.csv` (branch_id, city, state, country) for the funnel-account card.
- Cards use dataclasses (no new dependency).
- Near-misses cannot always break exactly one condition: the live funnel run showed that c2–c4 count only out-of-area deposits, so breaking c1 breaks them too (structuring c3/c4 likewise depend on c1/c2). Decision (user, 2026-10-03): conditions declare `depends_on`; a near-miss may also break its condition's dependents.
- The OpenAI authors use the Responses API: reasoning models reject function tools on chat completions.

### Deferred to Implementation

- The exact transaction `code` list: start with about 15 codes (CASH_DEPOSIT, CASH_WITHDRAWAL, WIRE_IN, WIRE_OUT, ACH_CREDIT, ACH_DEBIT, CARD_PURCHASE, CHECK_DEPOSIT, P2P_IN, P2P_OUT, PAYROLL, BILL_PAY, ATM_WITHDRAWAL, INTERNAL_TRANSFER_IN/OUT) and extend as cards need.
- Whether to use the Deep Agents built-in sandbox backend or our subprocess runner as its execute tool.

## High-Level Technical Design

> *Directional guidance for review, not implementation specification.*

```
cards/rf_cash_structuring/
  card.yaml                 # R1; status: conditions_approved
  examples/positive.py      # written by the example author against World
  examples/near_miss_c2.py  # breaks condition c2 only
  detector.sql | detector.py
  review.md                 # generated: conditions, detector, pass/fail table

src/redflag_sim/
  seeding.py
  world/   core.py (World, Customer, Account, post), draws.py (named draws), rules.py (normal model),
           interventions.py, codes.py, export.py
  cards/   schema.py (Card, Condition, VariationDimension), load.py
  sandbox/ runner.py (run_script, run_detector with timeout + import allowlist)
  detect/  hit.py, runner.py (DuckDB load, execute detector, normalize hits)
  stage_a/ authors.py (Deep Agent wrappers), pipeline.py (CLI entry)
```

Stage A loop for one card:

```
examples = example_author(card)               # one positive + one per condition
for attempt in 1..K:
    detector = detector_author(card, failures)
    results = [run_detector(detector, export(run_script(ex))) for ex in examples]
    failures = [r for r in results if r.fired != r.expected]
    if not failures: break
write review.md; status stays conditions_approved until a person marks detector_approved
```

## Implementation Units

- [x] **Unit 0: Archive superseded modules**

**Goal:** Move the archived design's code out of `src/` and `tests/` so the tree reflects the new architecture.

**Requirements:** n/a (cleanup)

**Dependencies:** None

**Files:**
- Move to `archive/legacy/`: `src/tools/{catalog,discovery,registry,patterns,scheduling,monitoring,networks,reference_loader,io,validation,transactions,entities,distributions}.py`, `src/agents/`, `src/prompts/`, `src/schemas/`, `src/workflow/`, `src/ontology/`, `src/config.py`, `main.py`
- Move to `archive/legacy/tests/`: matching tests in `tests/tools/`, `tests/agents/`, `tests/workflow/`
- Keep: `src/tools/seeding.py`, `tests/tools/test_seeding.py`

**Approach:** `git mv` into `archive/legacy/` (kept for reference, see `archive/README.md`). `pyproject.toml` sets `testpaths = ["tests"]` and ruff `extend-exclude = ["archive"]` so archived code is neither collected nor linted.

**Verification:** Done 2026-10-03. `uv run pytest` gives 3 passed (seeding only), and `uv run ruff check .` is clean.

- [x] **Unit 1: Package layout and dependencies**

**Goal:** Proper `redflag_sim` package with the new dependencies.

**Requirements:** foundation

**Dependencies:** Unit 0

**Files:**
- Modify: `pyproject.toml` (add build backend and package; add `duckdb`, `pyyaml`; drop `langgraph`, `langchain-anthropic` and `scipy` (OpenAI via `langchain-openai` is the model provider); dev: `pytest`, `ruff`)
- Create: `src/redflag_sim/__init__.py`; move `seeding.py` there
- Modify: `tests/conftest.py` (remove the `sys.path` hack); move the seeding test to `tests/test_seeding.py`

**Test scenarios:**
- Seeding tests pass when importing from `redflag_sim.seeding`

**Verification:** `uv sync && uv run pytest && uv run ruff check .` all pass.

- [x] **Unit 2: World core**

**Goal:** A deterministic in-memory world that enforces the invariants, with all randomness coming from named draws.

**Requirements:** R7, R8, R11, R26

**Dependencies:** Unit 1

**Files:**
- Create: `src/redflag_sim/world/core.py`, `src/redflag_sim/world/codes.py`, `src/redflag_sim/world/draws.py`
- Test: `tests/world/test_world_invariants.py`, `tests/world/test_world_determinism.py`, `tests/world/test_named_draws.py`

**Approach:**
- **Named draws (`draws.py`):** `world.draw(name, dist)` derives a per-name seed as `hash(world_seed, name)` (reuse the hashing in `seeding.py`), then samples from it. No code in the world core uses a shared sequential generator. IDs and Faker names also go through named draws (e.g. `cust/<n>/name`).
- `World(seed)` holds customers, accounts and an append-only ledger.
- `add_customer(...)` and `open_account(customer, opened, opening_balance, ...)`. Opening the account posts an opening-balance entry.
- `post(account, direction, code, amount, ts, counterparty=..., evidence=False)` validates:
  - the code is known and consistent with the direction/channel
  - the amount is greater than 0 and is quantized to cents
  - `ts` is not before the account was opened
  - the running balance stays at or above 0 (`allow_overdraft` is an explicit per-account opt-in)
- `transfer(src, dst, ...)` posts a matching debit/credit pair with the same timestamp.
- IDs are opaque tokens from named draws. Names come from Faker seeded per named draw.
- Posting order: the world collects intended postings and then applies them in timestamp order, so balance checks see true chronology, whichever order the rules ran in.

**Execution note:** Test-first. The invariants are the point of this unit.

**Test scenarios:**
- Overdraft rejected; allowed when the account opts in
- Posting before the account's open date rejected
- Amount 9999.999 stored as 9999.99 or 10000.00 per the documented rounding rule
- Unknown code rejected
- `transfer` keeps total balance across the two accounts unchanged
- Same seed and same calls give identical ledgers and IDs; a different seed gives different IDs
- `draw("a/b", ...)` returns the same value whether or not other draws happened before it, and in any call order
- Two different names under the same seed give independent values (spot-check that they aren't equal or correlated)

**Verification:** World tests pass.

- [x] **Unit 2b: Normal model and interventions**

**Goal:** Customers' everyday activity comes from rules. Red flags are applied as interventions on those rules, and counterfactual replay leaves everything outside the intervention unchanged.

**Requirements:** R7, R25, R26

**Dependencies:** Unit 2

**Files:**
- Create: `src/redflag_sim/world/rules.py` (rule protocol plus a few generic rules), `src/redflag_sim/world/interventions.py`
- Test: `tests/world/test_normal_model.py`, `tests/world/test_interventions.py`, `tests/world/test_counterfactual_replay.py`

**Approach:**
- **Rule:** a named object that, given a customer, an account and a period, proposes postings, using only named draws scoped under `<customer>/<period>/<rule>/...`.
- **Generic rules:** `Salary`, `Rent`, `CardSpend`, `OccasionalCash`, `AtmWithdrawal`. Each takes simple parameters (amount distribution, frequency) and posts at realistic times of day.
- `world.apply_normal_model(customer, start, end, rules=DEFAULT_RETAIL_RULES)` attaches the rules to the customer. Postings are generated when the world is materialized (on export, or on an explicit `build()`).
- `world.intervene(customer, window, replace=<rule name> | None, rule=<Rule>, evidence=True)`:
  - `replace` suspends that normal rule inside the window.
  - `rule` adds the red-flag behavior. It may create extra parties, e.g. counterpart customers and accounts.
  - Postings from the added rule are tagged as evidence.
- **Conflict check:** two interventions that both replace the same rule for the same customer, in overlapping windows, raise `InterventionConflict`.
- Keep it small: this unit ships enough rules for retail customers and the two prototype cards. Driving rules from the institution profile is Plan 003.

**Execution note:** Write the counterfactual replay test first. It's the property this unit exists for.

**Test scenarios:**
- A salaried retail customer over 180 days has about 2 salary credits per month, rent monthly, and no balance violations
- **Counterfactual replay:** build world A with a structuring intervention (5-day window) and world B with the same seed, customer and normal model but a 9-day window. Every transaction outside both windows is identical in A and B (same ID, amount and timestamp), and only the cash-deposit transactions inside the windows differ.
- Removing the intervention entirely leaves the normal-model transactions identical, except for the replaced rule inside the window
- An intervention that would overdraw is rejected with a clear error naming the rule and date
- Overlapping `replace` of the same rule raises `InterventionConflict`; non-overlapping windows are fine
- Evidence tags land only on the added rule's postings

**Verification:** Tests pass. A 180-day history for 3 customers with one intervention builds in under 1 second.

- [x] **Unit 3: CSV export with evidence separation**

**Goal:** Export the observable CSVs plus a separate evidence file.

**Requirements:** R8, R12

**Dependencies:** Unit 2

**Files:**
- Create: `src/redflag_sim/world/export.py`
- Test: `tests/world/test_export.py`

**Approach:** `export(world, out_dir)` writes `customers.csv`, `accounts.csv`, `transactions.csv` with fixed column order, plus `evidence.csv` (txn_ids tagged as evidence). Nothing else about evidence or roles reaches the observable files.

**Test scenarios:**
- Observable CSVs contain no column or value that matches an evidence tag or role label
- Re-export of the same world gives byte-identical files
- Column sets match `docs/architecture.md` (update the doc if the columns change)

**Verification:** Export tests pass. Files load in DuckDB with the expected types.

- [x] **Unit 4: Card schema and the two hand-written cards**

**Goal:** A typed card model and the first two cards, with conditions ready for human approval.

**Requirements:** R1, R2

**Dependencies:** Unit 1

**Files:**
- Create: `src/redflag_sim/cards/schema.py`, `src/redflag_sim/cards/load.py`
- Create: `cards/rf_cash_structuring/card.yaml`, `cards/rf_funnel_account/card.yaml`
- Test: `tests/cards/test_card_schema.py`

**Approach:** Use dataclasses or pydantic (pick whichever is already available after Unit 1, and avoid adding a dependency only for this). Validate that condition IDs are unique and that `required_fields` reference real export columns. Track `status` and `version`. Allow conditions to reference institution profile parameters (`profile.<segment>.<stat>`, R19) and to declare their own tunable `params` with ranges. The full profile schema comes in Plan 003. Here, the loader only needs to parse and preserve these references. Neither prototype card needs them.

**Test scenarios:**
- Both cards load
- A condition with a `profile.*` reference and `params` round-trips through the loader
- A duplicate condition ID is rejected
- A required field that is not an export column is rejected

**Verification:** Cards load. The user approves both conditions lists (status `conditions_approved`).

- [x] **Unit 5: Sandbox runner**

**Goal:** Run model-written scripts and detectors safely enough for local development.

**Requirements:** R3

**Dependencies:** Unit 1

**Files:**
- Create: `src/redflag_sim/sandbox/runner.py`
- Test: `tests/sandbox/test_runner.py`

**Approach:** Run the subprocess with `python -I`, a timeout, and a scratch cwd. An import-allowlist hook is injected through a bootstrap module. Inputs and outputs pass through files; stdout and stderr are captured and returned as a structured result.

**Test scenarios:**
- A script that loops forever is killed at the timeout
- `import socket` / `import subprocess` is blocked with a clear error
- An allowed script's output file is returned
- An exception's traceback is surfaced in the result

**Verification:** Runner tests pass.

- [x] **Unit 6: Detector runner and Hit**

**Goal:** Execute a detector against exported CSVs and normalize the hits.

**Requirements:** R3

**Dependencies:** Units 3, 5

**Files:**
- Create: `src/redflag_sim/detect/hit.py`, `src/redflag_sim/detect/runner.py`
- Test: `tests/detect/test_detector_runner.py`

**Approach:**
- `.sql` detectors: run in DuckDB. They must return the columns of `Hit`.
- `.py` detectors: define `detect(con) -> list[dict]`.

Both run inside the sandbox. `fired` means at least one hit. Also report whether the hits cover the example's evidence transaction IDs.

**Test scenarios:**
- A hand-written structuring SQL detector fires on a hand-built positive world and not on a 2-deposit world
- A detector returning malformed rows produces a clear validation error
- A Python detector using networkx works under the allowlist

**Verification:** Detector runner tests pass.

- [x] **Unit 7: Stage A authors (Deep Agents)**

**Goal:** LLM authors for examples and detectors, with isolation enforced by what each one receives.

**Requirements:** R3, R4

**Dependencies:** Units 2b, 4–6

**Files:**
- Create: `src/redflag_sim/stage_a/authors.py`, `src/redflag_sim/stage_a/prompts/{example_author,detector_author}.md`
- Test: `tests/stage_a/test_authors_offline.py` (fake model; checks inputs and outputs, not model quality)

**Approach:**
- Example author: input is the card plus the `World` API reference. Output is `examples/positive.py` and one `examples/near_miss_<cond>.py` per condition. Each script declares its expected outcome and the condition it breaks. Prompt it to write the positive as normal model plus one intervention, and each near-miss as the same script with only the intervention's settings changed. Named draws then keep everything else identical.
- *Follow-up, not in this plan:* produce near-misses mechanically by counterfactual replay of the positive's intervention, keeping the LLM author as a fallback for conditions that one setting change can't break.
- Detector author: input is the card plus a list of failures from previous attempts (example name, expected vs actual, the condition targeted). Output is `detector.sql` or `detector.py`.
- Both run as Deep Agents with a filesystem scoped to the card directory and a sandbox `execute` tool. Use a frontier OpenAI model via `langchain-openai`. Read the model name from `REDFLAG_SIM_MODEL`, with a default chosen at implementation time (check the current OpenAI model list), and the key from `OPENAI_API_KEY`. Never hardcode or log the key.

**Test scenarios:**
- With a fake model, the detector author's prompt never includes example file contents
- An example script that breaks a world invariant is reported back to the example author as an error, not silently dropped

**Verification:** Offline tests pass. One live run per card completes.

- [x] **Unit 8: Stage A pipeline and review report**

**Goal:** One command takes a card from `conditions_approved` to a review-ready detector.

**Requirements:** R4, R5

**Dependencies:** Unit 7

**Files:**
- Create: `src/redflag_sim/stage_a/pipeline.py` (CLI: `uv run redflag-sim stage-a cards/<id>`)
- Create: `cards/<id>/review.md` (generated)
- Test: `tests/stage_a/test_pipeline_offline.py`

**Approach:** Run the loop in the High-Level Technical Design with K = 3 detector attempts. `review.md` contains:
- the card's conditions
- the detector source
- a pass/fail table per example
- for each near-miss, a diff of its transactions against the positive, which should be confined to the intervention window
- the number of attempts used

A person sets `status: detector_approved` and bumps `detector_version`.

**Test scenarios:**
- With a fake detector that ignores the time window, the `near_miss_c4` failure is reported and fed into the next attempt
- The loop stops after K attempts and marks the card `needs_attention`

**Verification:** Live runs for both cards produce `review.md`. Record the results (attempts, failures caught) in the plan and as a `docs/solutions/` entry.

- [x] **Unit 9: Model-agnostic Deep Agents harness, Codex as an opt-in backend**

**Goal:** Authors keep running on Deep Agents. The model is any LangChain chat model (`provider:model`), so the project works for anyone who publishes or uses it with their own provider. Codex CLI is an opt-in backend for OpenAI models through a local login, with OS-level isolation.

**History:** On 2026-10-04 the user asked to route LLM calls through `codex exec`, then asked for both backends with Codex as the default. On 2026-11-09 the user decided (option A) to make Deep Agents the default again. Two reasons:
- Model-agnosticism was the reason for choosing Deep Agents.
- `codex exec` is a whole agent, not a chat-model endpoint, so it cannot sit under Deep Agents as just "the LLM call".

A public GitHub project also shouldn't require every user to have a Codex/ChatGPT login.

**Dependencies:** Units 7–8

**Files:**
- `src/redflag_sim/stage_a/backends.py`: `AuthorBackend`, `DeepAgentsBackend`, `CodexBackend`, `make_chat_model`, `make_backend`
- `src/redflag_sim/stage_a/tools.py`: author tools as functions, plus a CLI for Codex
- `stage_a/authors.py`, `stage_a/pipeline.py`, `cli.py`, prompts, `detect/runner.py`
- `pyproject.toml` extras `google`, `ollama`
- Tests: `tests/stage_a/test_codex_backend.py`, `tests/stage_a/test_tools_cli.py`, `tests/stage_a/test_authors_offline.py`

**Approach:**
- `REDFLAG_SIM_BACKEND=deepagents|codex` (default `deepagents`), or `--backend`.
- `REDFLAG_SIM_MODEL` is `provider:model` (default `openai:gpt-6.1-sol`; a bare name means OpenAI), built with `init_chat_model`. OpenAI models use the Responses API.
- Codex: see `docs/architecture.md`. It uses a permission profile that denies reads under `$HOME` except the workspace, source, venv and base Python, with network off. This was verified offline with `codex sandbox` on 2026-10-04.

**Verification:** offline tests pass. One live run per card on the default backend after the user confirms. A Codex live run is optional.

## Results (2026-10-03)

Live runs with `gpt-6.1-sol` (Responses API):

| Card | Run | Detector attempts | Examples passing | Notes |
|---|---|---|---|---|
| rf_cash_structuring | first | 1 | 5/5 | Positive gives 2 overlapping hits (one per window anchor) |
| rf_funnel_account | first | 1 | 5/5 | Example author reported that c1 cannot be broken in isolation, which led to `depends_on` |
| both | rerun with `--reuse-examples` after `depends_on` | 1 each | 5/5 each | Detectors rewritten, still pass |
| both | 2026-11-09, default backend `deepagents:openai:gpt-6.1-sol`, `--reuse-examples`, after review fixes | 1 each | 5/5 each | Unit 9 live check; `review.md` diff tables now reflect the payday/rent timing |

- Near-misses caught no detector mistake in live runs. The offline test shows the mechanism works (a window-ignoring detector is caught by `near_miss_c4` and fixed on the next attempt). The success metric below is therefore not yet met. Revisit with harder cards before concluding the guard is unnecessary.
- `/ce:review` fixes (2026-10-03): atomic card updates, SQL-only Stage A detectors, mid-month normal models, weekend payroll/rent timing. The committed examples and detectors for both cards still pass 5/5 when re-evaluated offline. Their `review.md` diff tables predate the payroll/rent change, so rerun with `--reuse-examples` before sign-off.
- Work dirs created before the scratch-space marker existed are refused by the guard (`refusing to delete ...`); delete `runtime/stage_a/<card>/` once by hand after upgrading.
- Both cards await human sign-off (`detector_approved`). The plan stays `active` until then.
- Learnings: `docs/solutions/{security-issues,logic-errors,integration-issues}/`.

## Success Metrics

- Both cards reach `detector_approved` within 3 detector attempts each.
- At least one near-miss catches a real detector mistake during development. This shows the guard is worth having; if none ever does, reconsider whether it's needed.

## Risks & Dependencies

- **Model writes examples that don't actually break the targeted condition**: the world core keeps them realistic, but not correct. Mitigation: each near-miss script must state which condition it breaks, and the review report shows this for the person to check. The review report also shows a diff of each near-miss's transactions against the positive. With named draws, that diff should be confined to the intervention window.
- **Over-engineering the normal model**: keep Unit 2b to a handful of generic rules. Add a rule only when a card needs it.
- **Sandbox escape**: the subprocess plus import hook is not a security boundary. Acceptable for local development with our own prompts. It must be revisited before any multi-user use.
- **Funnel-account detection needs geography/branch semantics**: `accounts.branch_id` and `transactions.branch_id` with a branch→region mapping may be needed. Add them to the export in Unit 3 if the card requires it.

## Sources & References

- **Origin document:** [docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md](../brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md)
- Architecture: [docs/architecture.md](../architecture.md)
- Archived design: [docs/archive/](../archive/)
