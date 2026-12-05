---
title: "feat: Stage B episode generator, run bundle and scoring"
type: feat
status: completed
date: 2026-11-11
revised: 2026-11-12
origin: docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md
---

# Stage B: episode generator, run bundle and scoring

## Overview

Stage A produces approved red flag cards with frozen detectors. Stage B turns them into the actual test data. For a run such as "10 episodes covering these 4 red flags", it:

1. Plans the slots: which red flags, which variation settings and which dates in the run period each episode gets. Every setting vector is checked as feasible first.
2. Has a generator agent write one episode script per slot against the world core.
3. Runs every approved detector on every episode after the agent's turn ends, then repairs, quarantines or masks.
4. Combines the accepted episodes and background customers into one dataset for the transaction monitoring system (TMS), plus per-episode folders for AI investigators.
5. Writes the answer key and a coverage report.
6. Scores TMS alerts or investigator answers against the key.

All of this is driven from the local app, as a background job.

*Revised 2026-11-12 after the Fable Advisor's design review; see "Review changes" at the end.*

## Problem frame

The system's purpose is labeled episodes that verifiably contain known red flags (see origin). Stage A only produces small, clear-cut examples that pin down a card's meaning and validate its detector. Nothing yet produces realistic, varied, multi-flag episodes with prior history, which is what an institution loads into its TMS and what an investigator is scored on.

## Requirements trace

From the origin doc:

- **R6:** approved cards plus N episodes give N varied episodes, with 1–3 targeted red flags each, across several customers and accounts.
- **R7:** a generator agent writes one script per episode: customers, accounts and opening balances, prior history, red flag activity.
- **R8:** world core invariants, already enforced.
- **R9:** every approved detector runs on every episode. Intended detectors fire on the tagged evidence; unintended ones stay silent. Failures get bounded repair.
- **R10:** spread across variation dimensions.
- **R11:** reproducibility. Restated here as script + seed + package version + profile-set hash (see the key decisions).
- **R12–R13:** observable CSVs without labels; a separate answer key.
- **R14:** TMS recall per red flag and per variation dimension.
- **R15:** investigator precision, recall and F1, plus evidence overlap.
- **R23:** a deterministic coverage allocator, with relaxations reported.
- **R25:** combined interventions, with conflicts caught.
- **R26:** named draws.
- **R27, R35:** runs are started from the app, with an estimate first.
- **R22, compatibility proposals:** deferred (see Scope boundaries).

Success criteria carried forward:

- A run of 10 episodes across 4 red flags gives only accepted episodes.
- Every label in the answer key is backed by a detector hit that covers the tagged evidence, and there are no unintended hits.
- The coverage plan meets its constraints (each flag at least k times, at least 2 multi-flag episodes) or names what it relaxed.
- The CSVs load without labels, and per-flag recall comes back.

From `docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md`:

- **R45:** this plan owns the background provider protocol (see the key decisions). Profile-driven populations plug in from the type coverage plan.
- **R59:** the run report states profile status.

## Scope boundaries

- **No TMS false-positive measurement.** Background customers make the data realistic and check detector silence; they don't measure precision.
- **Not adversarial.** The generator never sees the institution's TMS output.
- **The extra tables come from the type coverage plan** (2026-11-11-002). The bundle and data dictionary are generated from `export.COLUMNS`, not hard-coded.
- **No documents (R38) and no training variants (R39).** The bundle carries a format version, so later additions are additive. *Assumption:* the origin's "brainstorm R38/R39 before Stage B fixes its output format" is satisfied by that versioning, not by blocking.
- **SQL detectors only,** as in Stage A.
- **Transaction-only evidence in format version 1.** The type coverage plan's Phase 4 (Unit 10) generalizes evidence to rows of any observable table. When it lands, `evidence_txn_ids` becomes `evidence_refs`, acceptance and scoring work over references, investigator cuts include the referenced non-transaction rows, and the bundle format goes to version 2. Keep evidence handling behind one helper in `accept.py` and `score.py`, so that change is local.
- **Cut from v1, after review:**
  - **The model-written compatibility proposer (R22).** With 2–4 approved cards, the allocator pairs everything that passes `check_conflicts`. Add the proposer when there are enough cards for selection to matter.
  - **Incidental labels.** These are replaced by masking (see the key decisions).
  - **ID remapping and week-shifting at merge.** Dates are allocated up front instead.
  - **Automatic re-planning of failed slots.** The run is reported short.
  - **`report.html`.** Markdown only.
  - **TMS scenario-column mapping.**

## Context and research

### Relevant code and patterns

Plan 2026-11-09-001 is merged on master (`795e5e2`).

- **World core** (`src/redflag_sim/world/`):
  - `World.add_customer`, `open_account`, `apply_normal_model`, `intervene(..., evidence=<flag_id>)` and `transfer`
  - `interventions.check_conflicts`
  - `export.export`: `observable/` plus `answer/evidence.csv`, refusing tags in observable values
  - named draws in `world/draws.py`
  - branches are drawn per world today, so this plan adds a run-level branch seed
- **Examples:**
  - `cards/*/examples/*.py` use `build(settings=None) -> World` plus `SEED`. Episode scripts use the same shape.
  - `stage_a/examples.run_example` runs them sandboxed.
  - `realized_settings`, `settings_mismatches` and `world/measure.py` (`measure`, `measure_rows`) measure them.
- **Oracle:**
  - `stage_a/oracle.expected_verdict(card, realized)` gives a `Verdict` with `failing`, `undefined`, `ambiguous` and `indeterminate`.
  - It only checks parameters linked to a measured dimension. Conditions without parameters (structuring c1, funnel c1 "out of area", "same customer" grouping) are not checked. That limit shapes the acceptance rule below.
- **Checks:** `stage_a/checks.overcitation_check` and `likely_mishandled`. Stage A requires a detector's hits to cover every evidence transaction, and Stage B adopts the same coverage rule.
- **Detectors:** `detect/runner.run_detector` loads `observable/` only and returns `Hit`s with `txn_ids`, `account_ids` and `customer_ids`.
- **Background:** `stage_a/tools.background_worlds`. After this plan it becomes a caller of `stage_b/background.py`.
- **Agent harness:**
  - `stage_a/backends.py`: `AuthorBackend`, `DeepAgentsBackend` and `CodexBackend`. Codex tools are shell commands the agent runs inside its own sandbox, so anything a tool can read, the agent can read.
  - `stage_a/authors.py`: workspace preparation, feedback, `_remove_stray_files`.
- **App:**
  - `app/service.list_approved_cards()`: the run guard (approved version plus detector hash)
  - `app/jobs.py`, `app/store.py` (`SCHEMA`, `ADDED_COLUMNS`), `app/estimate.py`
  - the pages in `app/ui/pages/`

### Institutional learnings

- **`local-app-state-ownership-and-worker-recovery-2026-11-10`:** one writer per piece of state, written last. Test crash paths with real processes.
- **`deep-agents-openai-stage-a-gotchas-2026-10-03`:**
  - no-overwrite `write_file`, and no delete
  - offline `ScriptedModel` tests asserting what the agent receives
- **`named-draw-world-and-near-miss-edge-cases-2026-10-03`:** calendar edges, and non-empty set assertions.
- **`variant-sweep-oracle-span-and-semantics-2026-11-09`:**
  - existential vs. universal measures
  - the funnel c4 "all debits" caveat
- **`sandbox-import-guard-not-a-boundary-2026-10-03`:** detectors run in a root with only `inputs/` copies, and answer keys stay unreadable to sandboxed code.

## Key technical decisions

- **The generator never queries detectors.** Its one tool, `run_episode`, does build, invariants, per-flag measurement and the card oracle. On every backend it has no access to any `detector.*` file. Detectors run in the pipeline only after the agent's turn ends. Their outcome arrives as the next attempt's message, in fixed card-language wording. So detector feedback is at most 3 coarse signals per slot, which avoids hill-climbing on the detector and closes the Codex read path.
- **Acceptance requires agreement on evidence, not just a trigger.** For each targeted flag in an episode:
  1. **Tags are complete:** the slot's flags are all tagged, and no other flag is.
  2. **The settings match:** realized settings, measured on the tagged rows, match the requested ones within the existing tolerances.
  3. **The settings are clean:** for count, amount and span measures with a code filter, re-measuring over *all* rows on the evidence accounts inside the window gives the same value as the tag-based measure. Untagged activity of the same kind inside the window would otherwise mislabel the stratum. The funnel all-debits ratio is exempt, because the card itself counts ordinary debits; both values are recorded.
  4. **The oracle agrees twice:** `expected_verdict` says fire on the tagged rows *and* on the detector-cited rows.
  5. **The detector covers the evidence:** the intended detector's hits cover every tagged evidence transaction, as in Stage A, within the existing over-citation limit.
  6. **No other detector fires,** including on history and background.

  The answer key stores Jaccard(tagged, cited) per label.
- **Undefined verdicts are the generator's to fix.** When `Verdict.expected` is None (undefined, indeterminate or ambiguous), the feedback is "make this setting unambiguous", naming the card condition.
- **Repair first, quarantine only when a disagreement persists.**
  - The first time the oracle says fire but the detector is silent, the slot gets one repair attempt. Its feedback is neutral and in card language: it lists the card's conditions that have no numbers, such as "deposits by the same customer" or "branches outside the home area", for the generator to recheck.
  - If the disagreement persists, the slot is quarantined.
  - A card is flagged "needs review" in the report only when two or more slots quarantine on it.
  - The reverse case (the oracle says don't fire, the detector fires) is repaired as an unintended or off-target hit.
- **Mask, don't label, a co-occurrence that can't be repaired away.** Sometimes another approved detector fires on an episode and repairs can't remove it. The pair (episode, flag) is then recorded as an "unverified co-occurrence": it isn't added as truth and doesn't count toward coverage. For investigator scoring, that flag is excluded for that episode (no reward, no penalty). It is listed in the report.
- **Every multi-flag slot has an explicit arrangement and timing, chosen by the allocator.** Without this, a "two-flag" episode could be two unrelated customers stuck together.
  - **Arrangement** (who carries the red flags):
    - `same_customer`: every red flag is on one customer's accounts.
    - `linked`: different customers, connected by money flow the episode creates. For example, several depositors structure cash into one account that funnels it onward.
    - Unrelated customers are never allowed in a multi-flag slot.
  - **Timing** (when they happen):
    - `sequential`: non-overlapping windows, separated by a gap at least as long as the longer card's window. One customer can show one red flag in spring and another in autumn.
    - `concurrent`: overlapping windows. Allowed only when the flags don't interfere, which means both of these hold:
      1. `check_conflicts` passes (they don't replace the same activity), and
      2. the activity the cards measure doesn't overlap: no shared transaction code between the cards' measured dimensions on the same accounts. Otherwise one flag's transactions would change the other's measured settings, and the clean-window check would reject it anyway.
    - When concurrent isn't allowed, the allocator falls back to sequential.
  - The allocator mixes arrangements and timings across a run, so both appear when N allows. The slot spec carries them, and acceptance verifies them (see Unit 3).
- **Slots get their dates up front, so nothing is shifted at merge.**
  - The allocator places each slot's red flag window and history start inside the run period, and the slot spec carries them.
  - Opaque IDs come from per-slot seeds. The merge checks for ID collisions and fails loudly; the ID length must make collisions negligible, verified in tests.
  - Every world in a run uses one run-level branch seed, so they share one branch table by construction.
- **Reproducibility = script + seed + package version + profile-set hash,** all recorded in `manifest.json`.
- **The final check re-asserts every label.** It runs on the combined dataset and on each investigator cut, and checks two things:
  - every accepted label still fires with its evidence covered, and
  - no new unexplained hit appears.

  It doesn't only look for new hits.
- **Investigator cuts include background customers.** Each cut has its episode's customers plus a deterministic sample of 5–10 background customers, so investigator precision and evidence localization mean something.
- **Per-flag recall is reported twice:** on single-flag episodes only (the headline, unambiguous) and on all episodes (an upper bound, where an alert on a shared account credits each flag on it).
- **Feasibility probe before issuing a slot.** Stratified settings are sampled independently per dimension, so a combination can be infeasible (e.g. funnel `n_states=5` with `n_deposits=4`). Each sampled vector is first run through the card's own frozen positive example, `build(settings)` in the sandbox, then `settings_mismatches` and the oracle. On failure it is resampled, up to a bound; then the dimension stratum is relaxed and reported. No model calls are needed.
- **`stage_b/background.py` owns the background provider protocol.** v1's default provider wraps today's retail and small-business generators, and Stage A's `background_worlds` becomes a caller of it. The type coverage plan plugs profile-driven populations in behind the same protocol.
- **The coverage allocator is deterministic and greedy.**
  1. Place each targeted flag k times; k defaults to `max(1, floor(N·max_flags / targets))`, capped at 3.
  2. Pair or triple flags that pass `check_conflicts`, so that at least 2 slots are multi-flag where N allows.
  3. Stratify settings per dimension, then run the feasibility probe.
  4. Allocate dates.

  Relaxations are named.
- **The run has one owner for its state.** The worker writes the run's DB row last. Run directories live under `<home>/runs/<run_id>/`, which the sandbox denies to model code.

## Open questions

### Resolved during planning

- **TMS dataset vs. investigator folders.** One combined `observable/` for the TMS, and per-episode cuts (with background sample) for investigators. They share the same IDs.
- **What counts as "fired on the tagged evidence".** The hits cover every tagged evidence transaction, within the over-citation limit (adopted from Stage A).
- **TMS alert attribution.**
  - An alert matches an episode flag if its customer or account is in that flag's evidence set, and its date falls in `[window_start, window_end + 30 days]`.
  - Recall is reported twice (see the key decisions).
  - Alerts on background customers are listed as unmatched.
- **Prior history.** Every episode customer has at least 6 months before the earliest window. Detectors must be silent on it.

### Deferred to implementation

- **The over-citation limit for multi-customer episodes.** Start from `overcitation_check`'s values and tune on the first live run.
- **Exact feedback wording** for each failure kind. Iterate with the live generator, inside the fixed vocabulary.
- **Generator prompt size for 3-flag episodes:** full card YAML vs. card summaries.
- **The feasibility probe's resample bound** (start at 5 per slot).

## High-level technical design

> *This illustrates the intended approach and is directional guidance for review, not implementation specification. The implementing agent should treat it as context, not code to reproduce.*

```mermaid
flowchart TD
    A[Run spec: targeted cards, N, k, background size, run period, seed] --> G[Run guard: list_approved_cards + profile-set check]
    G --> L[Allocator: flags, settings, dates per slot]
    L --> P[Feasibility probe: card's positive example build settings + oracle]
    P -->|infeasible| L
    P --> S{For each slot}
    S --> Gen[Generator agent turn: writes episode.py, calls run_episode<br/>build + invariants + measure + oracle only]
    Gen --> D[Pipeline: run ALL detectors after the turn]
    D --> Chk[Acceptance: tags, settings, clean window, oracle x2, coverage, silence]
    Chk -->|fixable, attempts left| Gen
    Chk -->|oracle/detector disagree twice| Q[Quarantine; card flagged if 2+ slots]
    Chk -->|unremovable co-occurrence| Mk[Accept with masked flag]
    Chk -->|accepted| E[Episode store]
    Mk --> E
    E --> M[Combine: shared branches, collision check, background]
    M --> F[Final check: every label still fires on evidence, in combined data and each cut; no new hits]
    F --> B[Bundle]
    B --> Sc[Scoring]
```

The bundle layout:

- `observable/`: customers, accounts, transactions and branches CSVs, plus `data_dictionary.md`. Only this folder goes to the TMS.
- `investigator/<episode_id>/`: the same tables cut to the episode plus its background sample, and `candidates.md` (plain meanings of the targeted and distractor cards).
- `answer/`:
  - `answer_key.csv`: episode_id, flag_id, card_version, detector_sha256, evidence_txn_ids, account_ids, customer_ids, window_start, window_end, variation_settings, evidence_jaccard
  - `masked.csv`: episode_id, flag_id, reason
  - `episodes.csv`: episode_id, customer_ids, arrangement (`single`, `same_customer`, `linked`), timing (`single`, `sequential`, `concurrent`), script, seed. The report breaks recall down by arrangement and timing too.
  - `evidence.csv`
- `scripts/`: one script per episode, plus its seed.
- `manifest.json`: format version, run spec, card versions and hashes, package version, profile-set hash and status, model, backend.
- `report.md`: coverage, relaxations, quarantines, masked flags, failed slots, background summary, profile status.

## Implementation units

- [x] **Unit 1: Run spec, allocator and feasibility probe**

**Goal:** Turn a run request into N reproducible, feasible slots with dates.

**Requirements:** R6, R10, R23, R25, R11

**Dependencies:** none (Plan 2026-11-09-001 is merged)

**Files:**
- Create: `src/redflag_sim/stage_b/__init__.py`
- Create: `src/redflag_sim/stage_b/spec.py`: `RunSpec` and `Slot`, as frozen dataclasses with JSON round-tripping.
- Create: `src/redflag_sim/stage_b/allocate.py`: flag placement, conflict-aware pairing, stratified settings and date allocation.
- Create: `src/redflag_sim/stage_b/feasibility.py`: runs the card's frozen positive example with the slot's settings in the sandbox, then `settings_mismatches` and the oracle.
- Test: `tests/stage_b/test_allocate.py`, `tests/stage_b/test_spec.py`, `tests/stage_b/test_feasibility.py`

**Approach:**
- The allocator is a pure function; the feasibility probe is the only part that does I/O.
- Pairing uses `check_conflicts` on the cards' intervention kinds, which needs a cheap way to know what a card's interventions replace. Derive it from the positive example's built world.
- Dates: windows are spread across the run period, and history starts at least 6 months before each window.
- Multi-flag slots get an arrangement (`same_customer` or `linked`) and a timing (`sequential` or `concurrent`), with one window per flag. `concurrent` is chosen only when the non-interference test in the key decisions passes. Otherwise the slot falls back to `sequential`, with the required gap.

**Execution note:** Implement test-first.

**Patterns to follow:** `seeding.py`, `world/draws.py`, `stage_a/sweep.py` (dimension–parameter links), `stage_a/examples.run_example`.

**Test scenarios:**
- 10 episodes, 4 flags, k=2: each flag at least twice, and at least 2 multi-flag slots.
- N smaller than the number of targets: the relaxation names the flags left out.
- The strata cover each dimension's range.
- Same spec and seed give identical slots.
- Conflicting interventions are never paired.
- An infeasible vector (funnel `n_states=5`, `n_deposits=4`) is resampled. After the bound, the relaxation is reported.
- Every slot's window lies inside the run period, with at least 6 months of history before it.
- Structuring and funnel share the cash deposit code, so a structuring-plus-funnel slot is never `concurrent` on the same accounts. It gets `sequential` windows separated by at least the longer card's window.
- Two cards with disjoint measured codes and no conflict can be `concurrent`.
- A run with N ≥ 6 and at least 3 multi-flag slots contains both arrangements and both timings.
- No multi-flag slot is "unrelated customers".

**Verification:** A constraint matrix passes, and the probe rejects planted infeasible vectors without model calls.

- [x] **Unit 2: Episode script contract and the `run_episode` tool (no detectors)**

**Goal:** A sandboxed build-and-measure tool that never touches detectors.

**Requirements:** R7, R8, R11, R26

**Dependencies:** Unit 1

**Files:**
- Create: `src/redflag_sim/stage_b/episode.py`: run the script via `sandbox.run_script` and measure per flag (on tagged rows, and on all same-kind rows in the window).
- Create: `src/redflag_sim/stage_b/tools.py`: the `run_episode` entry, as in `stage_a/tools.py`.
- Modify: `src/redflag_sim/world/core.py`: `World(seed, branch_seed=None)`, so all worlds in a run share one branch table.
- Test: `tests/stage_b/test_episode.py`, `tests/stage_b/test_tool_isolation.py`

**Approach:**
- The contract matches the examples: `build(settings=None) -> World` and `SEED`. Scripts use `evidence=<flag_id>`, the slot's dates, and the run's branch seed, which the slot spec passes in.
- The report lists:
  - invariant errors
  - missing or extra flag tags
  - realized vs. requested settings
  - mismatches between the clean-window measure and the tag-based measure
  - oracle failures and undefined verdicts, as condition text
  - history-length or date-window violations
  - arrangement and timing violations:
    - `same_customer`: every flag's evidence is on one customer.
    - `linked`: there are transfers that connect the flags' customers.
    - `sequential`: the windows don't overlap and the gap holds.
    - `concurrent`: the windows overlap.
- The tool's run root holds only the script and the slot spec, never card detectors. The tool command has no path to the cards directory.

**Patterns to follow:** `stage_a/examples.run_example`, `realized_settings`, `settings_mismatches`; `stage_a/tools.run_example_report`; `world/measure.measure_rows`.

**Test scenarios:**
- A two-flag fixture episode (structuring plus funnel on one customer) gives settings per flag from that flag's tags.
- A normal cash deposit inside the structuring window gives a clean-window mismatch.
- The funnel all-debits ratio records both values without failing.
- Missing or extra flag tags are reported.
- Arrangement and timing violations are reported:
  - a `same_customer` slot whose evidence spans two customers
  - a `linked` slot with no connecting transfer
  - `sequential` windows that overlap
- A conflict surfaces as a world error.
- Short history or an out-of-window date is reported.
- Same script and seed give byte-identical exports.
- Isolation, on both backends' tool invocation paths:
  - the tool process can't open any `detector.*` (a planted file with a sentinel under the cards directory fails to open under seatbelt)
  - the tool's output never contains the sentinel
- Two worlds built with the same `branch_seed` give identical `branches.csv`.

**Verification:** Fixture episodes measure correctly, and the isolation tests pass under `REDFLAG_SIM_SANDBOX=seatbelt` and `guard`.

- [x] **Unit 3: Acceptance checker**

**Goal:** Classify an episode as accepted, repairable, masked or quarantined, using the six-part rule.

**Requirements:** R9, R13

**Dependencies:** Unit 2

**Files:**
- Create: `src/redflag_sim/stage_b/accept.py`
- Test: `tests/stage_b/test_accept.py`

**Approach:**
- Run every card from `list_approved_cards` with `run_detector` on an `observable/`-only copy.
- Apply the six-part rule.
- Evaluate the oracle on both the tagged rows and the detector-cited rows. Measuring the cited rows reuses `measure_rows`.
- Track how many disagreements a slot has already had, for the "repair once, then quarantine" rule.
- The result object carries:
  - generator-safe feedback, from a fixed vocabulary with no detector text, file names or hashes
  - an internal record for the report and audit

**Execution note:** Implement test-first, with a planted case per outcome.

**Patterns to follow:** `stage_a/checks.overcitation_check`, `likely_mishandled`; the Stage A coverage rule in `stage_a/pipeline.py`.

**Test scenarios:**
- A clean single-flag episode is accepted, with Jaccard recorded.
- Hits that cover only part of the evidence fail with "some of the tagged activity isn't part of the pattern" feedback.
- First oracle-fire/detector-silent: repairable, and the feedback lists the card's conditions without numbers. Second time: quarantined. Two quarantined slots flag the card; one doesn't.
- Deposits tagged across two customers for a same-customer card: repair feedback, not quarantine. The oracle on the cited rows disagrees, or the detector is silent, and on the first time it's repairable.
- The oracle is undefined: "make this setting unambiguous" feedback.
- The detector fires only on history: off-target feedback.
- An unremovable unintended detector, once attempts are exhausted: masked, and not in the answer key.
- A feedback scan finds no SQL keywords, `detector`, `.sql` or hash-like strings.
- Mutations (dropping the cited-rows oracle check; weakening coverage to "intersects") each fail a test.

**Verification:** Every branch is covered, and the mutation tests fail as intended.

- [x] **Unit 4: Generator agent and repair loop**

**Goal:** Turn a slot into an accepted episode, a masked acceptance or a recorded failure, in at most 3 attempts.

**Requirements:** R7, R9

**Dependencies:** Units 2–3

**Files:**
- Create: `src/redflag_sim/stage_b/generator.py`
- Create: `src/redflag_sim/stage_b/prompts/generator.md`: the world API reference, the script contract, dates and branch seed, the history rules, realism (varied names and businesses, distinct counterparties across episodes), and the isolation note.
- Test: `tests/stage_b/test_generator.py`

**Approach:**
- Each attempt is one agent turn. The agent can call `run_episode` freely, since it reveals nothing about detectors.
- When the turn ends, the pipeline runs acceptance (Unit 3). Its generator-safe feedback becomes part of the next attempt's message.
- Stray files are cleared before each attempt.
- The workspace holds the slot spec, the card YAML for the slot flags and earlier feedback.

**Patterns to follow:** `stage_a/authors.author_examples`, `_remove_stray_files`, `example_author_message`; `stage_a/backends.make_backend`.

**Test scenarios:**
- A `ScriptedModel` that succeeds first time: accepted, 1 attempt.
- Fail, fail, succeed: accepted on attempt 3. Each attempt's message contains the previous acceptance feedback.
- 3 failures: a failed slot with reasons.
- Isolation:
  - across all attempts, the received messages contain no detector SQL
  - the workspace listing has no `detector.*`
  - the number of detector runs equals the number of attempts, not the number of tool calls
- Stray files are cleared.

**Verification:** The offline tests pass. One opt-in live two-flag episode is accepted. *(2026-11-12: the offline tests pass; the opt-in live episode has not been run yet.)*

> **Note for Units 5–8 (plan 2026-11-15-002, institution profile).** Resolve the profile once per run (`institution_runtime.active_profile`) and pass it to the allocator (`allocate(..., institution=)`), the feasibility probe (`PositiveProbe(..., institution=)`) and every build. The run record and manifest store the profile's version and sha256 (and the full profile, as each build's `answer/institution.json` does). `list_approved_cards()` already leaves out cards the institution can't run. The Stage B run entry point (app page or job) must be refused until the institution is confirmed (`Service.institution_confirmed()`), like `start_stage_a`.

- [x] **Unit 5: Background provider, combine and final check**

**Goal:** One verified run dataset, plus investigator cuts.

**Requirements:** R9, R12, R13, R45 (protocol), R11

**Dependencies:** Unit 3

**Files:**
- Create: `src/redflag_sim/stage_b/background.py`: the `BackgroundProvider` protocol, plus a default provider wrapping today's retail and small-business generators.
- Modify: `src/redflag_sim/stage_a/tools.py`: `background_worlds` calls the provider.
- Create: `src/redflag_sim/stage_b/combine.py`: table union with the shared branch table, an ID collision check, the investigator cuts with a background sample, and the leak scan.
- Test: `tests/stage_b/test_combine.py`, `tests/stage_b/test_background.py`

**Approach:**
- No ID remapping and no date shifting.
- The final check reruns every detector on the combined data and on each cut. Every accepted label must still fire with its evidence covered, and any new or lost hit fails the run with a report.
- The background sample per cut is deterministic, from the run seed.

**Patterns to follow:** `world/export.py` (`COLUMNS`, leak refusal); `stage_a/tools.background_worlds`.

**Test scenarios:**
- Combining two fixture episodes plus background: IDs are unique, every foreign key resolves, and `branches.csv` appears once.
- A planted ID collision: the combine fails loudly.
- A planted interference (two episodes reuse a counterparty that a detector aggregates on) is reported.
- A planted lost hit (a label that stops firing in a cut) is reported.
- A cut contains its episode plus 5–10 background customers, and the same run gives the same sample.
- A planted tag in a memo makes the combine refuse.
- Same run gives byte-identical combined CSVs.

**Verification:** A fixture run passes the final check, and the planted failures are caught.

- [x] **Unit 6: Run pipeline, bundle and report**

**Goal:** `run_stage_b(spec)` takes a spec to a finished bundle, resumable per slot.

**Requirements:** R6, R11, R13, R59

**Dependencies:** Units 1–5

**Files:**
- Create: `src/redflag_sim/stage_b/pipeline.py`
- Create: `src/redflag_sim/stage_b/bundle.py`: the layout, `manifest.json`, `data_dictionary.md` from `COLUMNS`, and `candidates.md`.
- Create: `src/redflag_sim/stage_b/report.py`: `report.md`.
- Modify: `src/redflag_sim/cli.py`: a developer command `redflag-sim run` for opt-in live runs.
- Test: `tests/stage_b/test_pipeline.py`, `tests/stage_b/test_bundle.py`

**Approach:**
- The order is: guard → allocate and probe → slots (sequential, each persisted on completion) → combine → final check → bundle.
- Re-check the card hashes at the end.
- Failed slots leave the run short; the report says by how many and why.
- `candidates.md` uses plain meaning sentences, with no IDs from the answer key.

**Patterns to follow:** `stage_a/pipeline.run_stage_a`; `app/evidence_pack.py`.

**Test scenarios:**
- A fake generator with fixture scripts runs 4 slots and 2 cards end to end, and the layout matches.
- `observable/` has no answer files.
- Kill after slot 2, rerun: slots 1–2 aren't regenerated.
- A card hash changed mid-run fails the run.
- The report shows a relaxation, a quarantine, a masked flag and a short run from planted cases.
- The manifest has the package version and the profile-set hash.

**Verification:** A fixture bundle is complete. An opt-in live run (10 episodes, 2 prototype cards) meets its coverage, or reports exactly what it relaxed.

- [x] **Unit 7: Ground truth for self-evaluation** *(revised 2026-11-18)*

**Goal:** Every bundle carries a ground truth that a person can score their own monitoring system or AI investigator against, without any scoring code from us.

**Why revised:** there is no real monitoring system or AI investigator to evaluate yet (user, 2026-11-18). What's needed now is the ground truth in a separate file, plus the matching rules in writing. The scorer is deferred (below).

**Files:**
- Create: `src/redflag_sim/stage_b/ground_truth.py`: `ground_truth.csv` and `HOW_TO_EVALUATE.md` in `answer/`.
- Modify: `src/redflag_sim/stage_b/bundle.py` writes them.
- Test: `tests/stage_b/test_pipeline.py`

**Approach:**
- `answer/ground_truth.csv`: one row per (episode, red flag), CSV only. Columns: `episode_id`, `red_flag` (plain name), `flag_id`, `candidate_id`, `status` (`label` or `masked (don't score)`), `only_flag_in_episode`, `customer_ids`, `account_ids`, `evidence_txn_ids` (`;`-separated), `n_evidence_txns`, `window_start`, `window_end`, `alerts_count_until` (`window_end` + 30 days), `citation`, `statement`.
- `answer/HOW_TO_EVALUATE.md`: never load `answer/` into the system under test; the alert-matching rule (customer or account, date within `window_start`..`alerts_count_until`); recall per red flag, headline on single-flag episodes and an upper bound on all; background alerts listed apart and not read as false positives; investigator precision, recall, F1 and evidence overlap per episode, with masked flags ignored; a worked example; this run's labelled counts per red flag.

**Deferred: the scorer.** `redflag-sim score tms|investigator <bundle> <file>` (the original Unit 7: alert and answer file formats, readable errors on malformed files, hand-computed fixtures) waits until there is a real system to score. It should implement exactly the rules in `HOW_TO_EVALUATE.md`.

<details><summary>Original Unit 7 (scoring), kept for when the scorer is built</summary>

**Unit 7 (original): Scoring (TMS and investigator)**

**Goal:** Recall, precision and F1 reports from alerts or investigator answers.

**Requirements:** R14, R15

**Dependencies:** Unit 6

**Files:**
- Create: `src/redflag_sim/stage_b/score.py`
- Modify: `src/redflag_sim/cli.py`: `redflag-sim score tms|investigator <bundle> <file>`
- Test: `tests/stage_b/test_score.py`

**Approach:**
- **TMS:** an alert CSV with customer_id and/or account_id plus alert_date. The output has:
  - single-flag recall per flag (the headline)
  - all-episode recall per flag (an upper bound)
  - recall per variation stratum
  - episode-level detection
  - unmatched alerts
- **Investigator:** JSON/CSV of episode_id → flags (by candidate name or ID) plus evidence txn IDs. The output has precision, recall and F1 per episode and macro-averaged, and evidence Jaccard. Masked flags are excluded for their episode.

**Execution note:** Implement test-first, against hand-computed numbers.

**Test scenarios:**
- An alert inside the window plus grace credits the flag; 40 days after the window doesn't.
- An alert on a background customer is unmatched.
- An alert on a shared account counts in the all-episode recall but not the single-flag recall.
- Claiming every candidate gives high recall and low precision.
- A masked flag claimed by the investigator is neither rewarded nor penalized.
- Malformed files give readable errors.

**Verification:** Scores on hand-built fixtures match exactly.

</details>

- [x] **Unit 8: App integration (runs and results pages)** *(revised 2026-11-24)*

**Goal:** A non-technical user starts a run in the app, sees the cost first, watches it progress, resumes it after a stop, and downloads three separate files: the monitoring-system data, the investigator pack and the private answer key with the ground truth. There's no scoring in the app: the scorer is deferred with Unit 7.

**Requirements:** R27, R35. R14 and R15 are met by the ground truth and `HOW_TO_EVALUATE.md` (Unit 7), not by an upload.

**Dependencies:** Units 6–7 (merged)

**Files:**
- Modify: `src/redflag_sim/app/store.py`: a `runs` table in `SCHEMA`.
- Modify: `src/redflag_sim/app/jobs.py`: kind `stage_b` in `execute`'s handler table; the module docstring lists it.
- Modify: `src/redflag_sim/app/estimate.py`: `DEFAULT_TOKENS["stage_b"]`, per episode.
- Modify: `src/redflag_sim/app/service.py`: the run methods below.
- Modify: `src/redflag_sim/cli.py`: `redflag-sim run` records its run in the `runs` table too, so the app lists CLI runs (the guards stay as they are).
- Create: `src/redflag_sim/app/downloads.py`: builds the three zips from a bundle (pure and deterministic).
- Create: `src/redflag_sim/app/ui/pages/runs.py` ("Create test data") and `src/redflag_sim/app/ui/pages/results.py` ("Results"); register both in `app/ui/Home.py` after Approve.
- Test: `tests/app/test_runs_service.py`, `tests/app/test_downloads.py`, `tests/app/test_runs_pages.py` (AppTest)

**Interfaces:**
- `runs` table: `run_id TEXT PRIMARY KEY`, `spec TEXT` (JSON from `RunSpec.to_dict`), `run_dir TEXT`, `job_id INTEGER` (the latest job), `status TEXT` (`queued`, `running`, `complete`, `short`, `failed` or `stopped`), `summary TEXT` (JSON: episodes accepted out of planned, relaxations, quarantines and cards needing review, in plain words), `created TEXT`, `finished TEXT`.
- `Service.runnable_cards() -> list[ApprovedCard]`: `list_approved_cards(self.paths)` minus `unrunnable_cards()`.
- `Service.estimate_run(n_episodes: int) -> Estimate`: `estimate("stage_b", ...)` with `units=n_episodes`. History comes from finished `stage_b` jobs, divided by each run's episode count so it's per episode.
- `Service.start_run(session, *, flag_ids, n_episodes, period_start, period_end, max_flags=2) -> str`: validates, builds the `RunSpec`, inserts the row, submits the job and returns `run_id`.
- `Service.resume_run(session, run_id) -> int`: a new `stage_b` job for the same run directory. Allowed only when the run is `failed` or `stopped`.
- `Service.run_stage_b_job(job) -> tuple[usage, model]`: calls `pipeline.run_stage_b` with `institution=active_profile(self.paths)`, `unavailable=self.unrunnable_cards()`, `on_progress=lambda m: jobs.progress(...)`, and the run directory `self.paths.runs / f"stage_b_{run_id}"`. It then stores the status and summary from `RunResult`.
- `Service.runs() -> list[dict]`, `Service.run(run_id) -> dict`, `Service.run_report(run_id) -> str` (the bundle's `report.md`).
- `Service.run_download(session, run_id, kind, *, confirmed=False) -> tuple[str, bytes]`: `kind` is `monitoring`, `investigator` or `answer`. `answer` without `confirmed=True` raises `NotAllowed`. Returns a filename and the zip bytes, and the download is recorded in the audit.
- `downloads.zip_folder(bundle_dir, kind) -> bytes`. What each zip holds:
  - `monitoring`: `observable/` only (the four tables plus `data_dictionary.md`).
  - `investigator`: `investigator/` only.
  - `answer`: `answer/`, `scripts/`, `manifest.json` and `report.md`.

**Approach:**
- **The start form.**
  - The red flags to include: a multiselect of `runnable_cards()` by plain name. Cards that can't run are listed with the reason from `unrunnable_cards()`.
  - The number of episodes, 1 to 25 (`MAX_EPISODES = 25`).
  - The test period, defaulting to the twelve full months before today. *(Fixed 2026-11-26: six months always failed, because each episode's six months of history sit inside the period. A period under seven months is now refused at start.)*
  - At most how many red flags one episode may have (1–3, default 2), with a one-line explanation.
  - The estimate (`estimate_run(...).describe()`) is shown above the start button and updates with the episode count.
  - The seed is drawn by the service and recorded. `run_id` is `run_<UTC timestamp>_<4 random hex>`, which says nothing about the red flags.
- **Refusals in plain words:** no session; the institution not confirmed; no card chosen; a chosen card no longer runnable, or its detector changed (re-read at start, and again by `pipeline.guard` in the job); a run already queued or running (one run at a time in v1); more than 25 episodes; a period that ends before it starts.
- **Unanswered playbook questions (from line 614):** `approval_blockers` and `_refuse_unanswered` also cover questions a re-route left unanswered. A card with open questions can't be approved, so it never reaches the run form.
- **Progress:** the Runs page polls with `st.fragment(run_every="3s")`, like `check.py`. It shows the job's progress line (`Planning the episodes`, `Episode 3 of 10`, ...) and a list of earlier runs with their status.
- **A stop or crash:** when `jobs.recover` fails the job, the run row reads `stopped`, with "The app stopped during this run. Finished episodes are kept; resume to finish the rest." and a **Resume** button. A `RunError` from the job is `failed`, and its message is shown as is (the pipeline's messages are already plain). A `BackendError` is `stopped` and can be resumed. *(Fixed 2026-11-26: a provider exception such as `openai.APIConnectionError` is also `stopped`, and a run that can't be planned is `failed` with no Resume.)*
- **The Results page** (picked from finished runs):
  - A plain summary: episodes made out of planned, what was relaxed, quarantined or masked and why, and each card flagged for review with a link to its Approve page.
  - The three downloads, each with one line on who it's for:
    1. **Data for your monitoring system** (`monitoring`).
    2. **Investigator test pack** (`investigator`).
    3. **Answer key — keep private** (`answer`), behind a checkbox: "I understand this file shows which customers have which red flags. Loading it into the system being tested would make the test meaningless." The download button appears only once it's ticked.
  - A short "How to score your system" note pointing to `HOW_TO_EVALUATE.md` inside the answer key.
- **Audit:** run started, resumed, finished (with status) and each download (kind only).

**Patterns to follow:** `app/service.start_stage_a`, `run_stage_a_job`, `estimate_stage_a`; `app/ui/pages/check.py` (`st.fragment(run_every=…)`, `job_status`); `act` for refusals shown as messages.

**Review focus:**
- **The monitoring zip must not reveal the answer.** `manifest.json` names the targeted red flags, `scripts/` builds them and `report.md` describes them, so all three go only in the answer zip. The test asserts that the monitoring zip's file list is exactly `observable/`.
- **A card's detector changing between the form and the job.** The job's guard refuses it, and the run row shows the plain message, not a traceback.
- **Two clicks on Start.** The second is refused while the first run is queued.
- **Resuming after the institution changed.** The pipeline's pin refuses it ("started with a different institution profile"). The page says to start a new run.
- **A huge period or 25 episodes with no price set.** The estimate says the cost is unknown, as for Stage A, rather than showing $0.

**Test scenarios:**
- `start_run` without a session, before the institution is confirmed, with no cards, with 26 episodes and with a reversed period: each is refused with its message, and no row or job is created.
- A card whose detector hash changed after approval isn't offered, and `start_run` naming it is refused.
- With a fake author and `FixtureAuthor`, `run_pending` takes a 2-episode run to `complete`: the row has a summary and the bundle exists.
- The progress text changes as slots finish (recorded through `jobs.progress`).
- A worker killed mid-run (`jobs.recover`) leaves the run `stopped`. `resume_run` finishes it without regenerating finished slots (the slot outcome files are unchanged).
- `resume_run` on a complete run is refused.
- `zip_folder("monitoring")` holds only `observable/...` entries. `investigator` holds only `investigator/...`. `answer` holds `answer/ground_truth.csv`, `answer/HOW_TO_EVALUATE.md`, `manifest.json` and `scripts/`. Zipping twice gives identical bytes.
- `run_download("answer")` without `confirmed` is refused. With it, the download is audited.
- A run started from the CLI appears in `runs()`.
- AppTest: the estimate is visible before Start; the answer-key button is absent until the box is ticked; a `stopped` run shows Resume; a card flagged for review links to its page.

**Verification:** `uv run pytest` and `uv run ruff check .` pass. A manual walk-through in the app (opt-in and paid, so only with approval) goes from the form to a finished run to the three downloads.

## System-wide impact

- **Interaction graph:**
  - Runs read cards only through `list_approved_cards`.
  - The background provider protocol is shared with Stage A's background check (Unit 5 makes Stage A a caller).
  - `World(branch_seed=…)` is a new optional argument, and existing scripts are unaffected.
- **Error propagation:**
  - Slot failures are contained.
  - Run-level failures (guard, final check, hash change) stop the run with a plain message, keeping the slot artifacts.
- **State lifecycle risks:** one writer per run row and directory; resumable runs; delete-run removes both and writes an audit row.
- **API surface parity:** the CLI and the app share `pipeline.run_stage_b` and record runs in the same `runs` table. Scoring code (`score.py`) is deferred with Unit 7.
- **Integration coverage:** the final check, crash-resume, the tool isolation under seatbelt and the download separation need the fixture end-to-end test and the opt-in live run.

## Risks and dependencies

- **Generator cost.** Mitigations: the estimate first, the 25-episode cap, sequential resumable slots, and the feasibility probe, which removes wasted attempts.
- **Boundary settings produce disagreements.** This is by design, since thresholds are where TMS misses happen. Repair-once plus the two-slot threshold keeps healthy cards from being flagged by generator mistakes.
- **Clean-window rule strictness.** Normal activity of the same kind near the window will often need repair. The generator prompt says so explicitly, and the funnel all-debits case is exempt.
- **Interference only visible after combining.** Covered by the final check and the prompt guidance on distinct counterparties.

## Documentation and operational notes

- `docs/architecture.md`: the Stage B flow, the acceptance rule, masking, the bundle, scoring, the background provider ownership, and the reproducibility tuple.
- `docs/user_guide.md`: running a test, which file goes where, keeping the answer key private, scoring with `HOW_TO_EVALUATE.md`.
- `/ce:compound` after the first live run: generator behavior, quarantine causes, the clean-window repair rate.

## Review changes (2026-11-12, Fable Advisor)

All 12 of the advisor's findings on the two plans were judged material; the Stage B ones are incorporated here:

1. Detectors no longer run inside the generator's tool.
2. Acceptance now requires coverage plus the oracle on both row sets, with repair-once-then-quarantine and undefined verdicts handled.
3. Incidental labels are replaced by masking.
4. No remap or shift: dates are allocated up front, there's a shared branch seed, and the final check re-asserts every label.
5. The clean-window re-measure.
6. The feasibility probe.
7. Background customers in investigator cuts.
8. Recall reported on single-flag episodes and on all episodes.

From finding 12, the model compatibility proposer, re-planning, `report.html` and scenario mapping are cut from v1, and `stage_b/background.py` owns the provider protocol.

## Review changes (2026-11-15, Fable Advisor, merged branches)

The advisor reviewed Units 1–4 after the approval refinements (R62–R66) and type coverage Phase 1 had merged. Fixed on `fix/review-merged-branches`:

1. Stage B now measures through `Card.measure_for` (condition scope) everywhere: episode checks, acceptance and the feasibility probe. A scoped ratio is now checked in the clean window, not exempt.
2. A verdict inside a margin (`"either"`) is a generator problem in card language, and `run_episode` reports it as not OK. The allocator draws over `usable_range`, which excludes the margin bands, and the probe rejects any draw inside a margin.
3. Implied co-occurrence. A hit that cites only the slot's evidence is never off-target and never repair feedback. Another card that fires that way is masked from the first attempt. The probe runs the other approved detectors on the built positive and prefers settings that imply nothing; otherwise it records an `implied_co_occurrence` relaxation.
4. The generator gets its playbook fragments.
5. The clean window covers all of the evidence customer's accounts, and when extra rows are cited, the cited-row measures must match the slot.
6. An amount setting allows ±10% (`slot_mismatches`).
7. Detector errors are reported as `detector_errors` and count towards needs review.

Still open:

- **Unit 7, live (needs approval):** regenerate the repo cards' positive examples under the current contract before using them as Stage B fixtures. The committed funnel positive ignores `outflow_ratio`: asked for 0.82, it builds 0.9.
- **Unit 8:** connect the re-route's unanswered playbook questions to `_refuse_unanswered` and `approval_blockers`. This is harmless while 1A has no questions. *(Now part of Unit 8's approach.)*
- ~~**Background provider (found in Unit 8, 2026-11-24):**~~ *Fixed on the same branch.* About 1 seed in 20 made `DefaultBackground` overdraw a small business's account, because the small-business rules had no drift (mean monthly net −$52). The card settlement median is now $2,200 (about +$3,000 a month); 300 seeds build with no overdraft. The Unit 8 tests still pin the run id and seed, for reproducibility.
- **Unit 6:** the pipeline should pass `detectors=` to `PositiveProbe` and add `(slot, flag)` pairs from `detector_errors` to `cards_needing_review`.

## Sources and references

- **Origin document:** [docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md](../brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md)
- **Related requirements:** [docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md](../brainstorms/2026-11-10-red-flag-type-coverage-requirements.md) (R45, R59)
- **Predecessor plan:** [docs/plans/2026-11-09-001-feat-guided-card-approval-local-app-plan.md](2026-11-09-001-feat-guided-card-approval-local-app-plan.md)
- **Companion plan:** [docs/plans/2026-11-11-002-feat-red-flag-type-coverage-plan.md](2026-11-11-002-feat-red-flag-type-coverage-plan.md)
