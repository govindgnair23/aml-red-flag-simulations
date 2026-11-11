---
title: "feat: Stage B episode generator, run bundle and scoring"
type: feat
status: active
date: 2026-11-11
origin: docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md
---

# Stage B: episode generator, run bundle and scoring

## Overview

Stage A produces approved red flag cards with frozen detectors. Stage B turns them into the actual test data. For a run such as "10 episodes covering these 4 red flags", it does the following:

1. Plans which red flags, combinations and variation settings each episode gets.
2. Has a generator agent write one episode script per slot against the world core.
3. Runs every approved detector on every episode, and repairs or quarantines failures.
4. Merges the accepted episodes into one dataset for the transaction monitoring system (TMS), plus per-episode folders for AI investigators.
5. Writes the answer key and a coverage report.
6. Scores TMS alerts or investigator answers against the key.

All of this is driven from the local app, as a background job.

## Problem frame

The system's purpose is labeled episodes that verifiably contain known red flags (see origin). Stage A only produces small, clear-cut examples whose job is to pin down a card's meaning and validate its detector. Nothing yet produces realistic, varied, multi-flag episodes with prior history, which is what an institution loads into its TMS and what an investigator is scored on.

## Requirements trace

From the origin doc:

- **R6:** approved cards plus N episodes give N varied episodes, with 1–3 targeted red flags each, across several customers and accounts.
- **R7:** a generator agent writes one script per episode: customers, accounts and opening balances, prior history, red flag activity.
- **R8:** the world core's invariants hold. They are already enforced.
- **R9:** every approved detector runs on every episode. Intended detectors fire on the tagged evidence; unintended ones stay silent. Failures get bounded repair.
- **R10:** episodes are spread across each card's variation dimensions.
- **R11:** each episode is reproducible from its script plus its seed.
- **R12–R13:** observable CSVs without labels; a separate answer key.
- **R14:** TMS scoring gives recall per red flag and per variation dimension.
- **R15:** investigator scoring gives precision, recall and F1 per episode, plus evidence overlap.
- **R22:** compatible pairs and triples are proposed with a rationale and a probability.
- **R23:** a deterministic coverage allocator, with relaxations reported.
- **R25:** interventions are combined, and conflicts are caught before generation.
- **R26:** named draws.
- **R27, R35:** runs are started from the app, with an estimate first.

Success criteria carried forward:

- A run of 10 episodes across 4 red flags gives only accepted episodes.
- Every label in the answer key is backed by a detector hit on tagged evidence, and there are no unintended hits.
- The coverage plan meets its constraints when that's possible: each flag at least k times, at least 2 multi-flag episodes. Otherwise it names the constraint it relaxed.
- An institution can load the CSVs without seeing labels and get recall per flag back.

From `docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md`:

- **R45:** background population. This plan adds the hook and a simple default; profile-driven backgrounds come with the type coverage plan.
- **R59:** the run report states which normal behavior profiles were used and whether each was signed off.

## Scope boundaries

- **No TMS false-positive measurement.** Background customers exist to make the data realistic and to check that detectors stay silent; they don't measure TMS precision (see origin).
- **Not adversarial.** The generator never sees the institution's TMS output.
- **The extra tables come from the type coverage plan** (2026-11-11-002): no parties, relationships, events or watchlists here. Stage B exports whatever the world core supports at the time; the bundle and the data dictionary are generated from `export.COLUMNS`, not hard-coded.
- **No documents or artifacts (R38).** Training-use variants (R39) are out of scope too. The bundle has a manifest version, so a later format change is additive. *Assumption:* the origin's "brainstorm R38/R39 before Stage B fixes its output format" is satisfied by keeping the format versioned and extensible, not by blocking on those brainstorms.
- **SQL detectors only,** as in Stage A (see `docs/solutions/security-issues/sandbox-import-guard-not-a-boundary-2026-10-03.md`).
- **No Jev in this plan.** Compatibility uses the same swappable typed-decision pattern as triage. Jev arrives with the type coverage plan.

## Context and research

### Relevant code and patterns

This plan builds on branch `feat/local-app-guided-approval` (Plan 2026-11-09-001), which must be merged first.

- **World core** (`src/redflag_sim/world/`):
  - `World.add_customer`, `open_account`, `apply_normal_model`, `intervene(..., evidence=<flag_id>)` and `transfer`
  - `interventions.check_conflicts`
  - `export.export`, which writes `observable/` and `answer/evidence.csv`, and refuses to write tags into observable values
  - named draws in `world/draws.py`
- **Example scripts:**
  - `cards/*/examples/*.py` define `build(settings=None) -> World` with `SEED`. Episode scripts use the same shape.
  - `stage_a/examples.py` runs them through `run_example` in the sandbox. `realized_settings`, `settings_mismatches` and `world/measure.py` compute variation settings from a flag's evidence rows.
- **Card oracle and sweep:**
  - `stage_a/oracle.expected_verdict(card, realized)` gives the expected verdict from approved card parameters. It is the third party in acceptance (see the key decisions below).
  - `stage_a/sweep.py` shows how verdicts are compared.
- **Detectors and checks:**
  - `detect/runner.run_detector` loads `observable/` only and returns `DetectorResult` with `Hit`s carrying `txn_ids`, `account_ids` and `customer_ids`.
  - `stage_a/checks.py` has `background_check` and `overcitation_check`. `stage_a/tools.background_worlds` builds simple retail and small-business background worlds.
- **Agent harness:**
  - `stage_a/backends.py` (`AuthorBackend`, `make_backend`, `DeepAgentsBackend`, `CodexBackend`) and `stage_a/authors.py`, which handles workspace preparation, feedback messages, tool commands and `_remove_stray_files`.
  - Prompts live in `stage_a/prompts/*.md`.
- **Typed decision pattern:** `intake/routing.py` (`TriageRouter` protocol, `ModelRouter` with JSON validation and one retry, `Routing` with probabilities).
- **App:**
  - `app/service.py`: `Service`, `Session` checks, and `list_approved_cards()` as the run guard (approved version plus detector hash).
  - `app/jobs.py`: kinds, worker, `progress`, `finish` with usage.
  - `app/store.py`: SQLite schema with `ADDED_COLUMNS` for upgrades.
  - `app/estimate.py`, `app/ui/pages/*`.
  - The architecture doc's Local app section.

### Institutional learnings

- **`local-app-state-ownership-and-worker-recovery-2026-11-10`:** each piece of state has exactly one writer, which writes it last. Test crash paths with real processes. Run the suite once under `REDFLAG_SIM_SANDBOX=guard`. A run's status, its files and its DB rows need a declared owner.
- **`deep-agents-openai-stage-a-gotchas-2026-10-03`:**
  - Deep Agents' `write_file` doesn't overwrite, and there is no delete, so artifact hygiene needs `_remove_stray_files`.
  - Offline agent tests use a `ScriptedModel` and assert what the agent *receives*.
- **`named-draw-world-and-near-miss-edge-cases-2026-10-03`:**
  - Mutation-test the core filters.
  - Assert that sets are non-empty.
  - Test calendar edges.
- **`variant-sweep-oracle-span-and-semantics-2026-11-09`:**
  - Span measures vs. qualifying subsets, and calendar vs. rolling windows.
  - The funnel card's c4 counts *all* debits, so ordinary debits can push a boundary episode over. Expect this in acceptance and route it to quarantine, not to repair.
- **`sandbox-import-guard-not-a-boundary-2026-10-03`:** detectors run in a root that holds only `inputs/` copies, and an episode's answer key is never in a path a sandboxed process can read.

## Key technical decisions

- **Three-party acceptance: the card's oracle, the detector and the generator's tags must agree.** For each targeted flag in an episode:
  - The realized settings, measured on that flag's evidence rows, must make `expected_verdict` say "fire".
  - The detector must have a hit whose cited transactions overlap the flag's tagged evidence.
  - The realized settings must match the slot's requested settings, within the existing tolerances.

  Rationale: the generator can't see detector code, so its feedback has to come from the card.
- **Repair only what the generator can fix; quarantine disagreements.**
  - *Generator problems* go back to it as feedback, at most 3 attempts per slot: a world invariant error, a settings mismatch, a card condition the oracle says isn't met, or an unintended detector firing.
  - *Oracle–detector disagreements* (the oracle says fire, the detector is silent, or the reverse) quarantine the episode. The card gets a plain-language "needs review" flag in the run report. Generator feedback can't resolve these, and repeating them would push the generator toward the detector's blind spots.
- **Unintended firing that is genuinely present becomes an incidental label, not a failure.** Some combinations naturally contain another approved red flag, e.g. structured deposits into a funnel account. This is accepted only if:
  - the repair attempts couldn't remove it, and
  - the other card's oracle confirms its conditions on that detector's cited transactions.

  The answer key then records the flag with `label_source=incidental` and the detector's cited transactions as evidence. It counts as truth for investigator scoring, so an investigator isn't penalized for being right. It doesn't count toward targeted coverage. Otherwise the slot fails.
- **Episodes are built separately, then merged into one dataset.** Each slot builds its own world, so repair and reproducibility stay per episode. Merging:
  - remaps IDs deterministically into one opaque run-wide ID space
  - shares one branch table
  - aligns all episodes to a common run period
  - runs every detector once more on the merged dataset, to catch interference across episodes (e.g. aggregation by counterparty name)

  The TMS gets the merged dataset. Investigators get per-episode folders cut from it, using the same IDs.
- **Background customers are a pluggable provider.** v1 reuses `stage_a/tools.background_worlds`-style retail and small-business customers. The default is 20 per run, and the user can change it. Every detector must stay silent on them. The type coverage plan swaps in profile-driven populations (R45) behind the same interface.
- **The coverage allocator is deterministic and greedy.**
  1. Place each targeted flag k times; k defaults to `max(1, floor(N·max_flags / targets))`, capped at 3.
  2. Place proposed compatible pairs and triples at least once, highest probability first, where N allows.
  3. Spread variation settings with stratified sampling across each dimension's range, per flag, seeded.

  Relaxations are reported by name.
- **Compatibility uses the typed-decision pattern.** A `CompatibilityProposer` protocol has a `ModelProposer` implementation (frontier-model JSON, validated, one retry), mirroring `intake/routing.py`. It proposes pairs and triples with a rationale and a probability. Proposals below 0.5 are dropped. Jev can be plugged in later.
- **The generator works through a tool, like the Stage A authors.** Its workspace holds the slot spec, the card YAML for its flags (never detectors), a world API reference and earlier feedback. Its one tool, `run_episode`, runs the script in the sandbox. It reports invariant errors, realized vs. requested settings, and per-flag pass/fail with the card conditions the oracle says fail. It never reports SQL, detector text or hit internals beyond "fired on your evidence / didn't / fired elsewhere".
- **The run has one owner for its state.** The job worker writes the run's DB row last; the run directory is written before the row is marked complete. Run directories live under `<home>/runs/<run_id>/`, which the sandbox already denies to model code.

## Open questions

### Resolved during planning

- **One dataset or per-episode CSVs?** Both: merged for the TMS, per-episode cuts for investigators (see the decisions above).
- **What counts as "fired on the tagged evidence"?** At least one hit whose `txn_ids` intersect the flag's evidence, and over-citation within the card's existing over-citation check thresholds. Hits that cite only non-evidence transactions count as unintended.
- **TMS alert attribution.** An alert matches an episode flag when its customer or account belongs to that flag's evidence accounts or customers, and its date falls in `[window_start, window_end + grace]`, with a default grace of 30 days. When two flags share an account, an alert credits both. The report shows "episode detected" next to "flag detected", so the ambiguity is visible. An optional alert column naming the TMS scenario can be mapped to cards by the user to break ties.
- **Prior history.** Every episode customer has at least 6 months of normal-model history before the earliest red flag window. Detectors must be silent on it; this is already part of R9.

### Deferred to implementation

- **Overlap and over-citation thresholds** for acceptance. Start from `overcitation_check`'s current thresholds and tune them on the first live run.
- **Whether a failed slot is re-planned automatically.** The allocator would swap in different settings for the same flags; or the run is reported short. Decide after seeing failure rates. The default is re-plan once, then report short.
- **Exact `run_episode` report wording.** Iterate on it with the live generator.
- **Generator prompt size for 3-flag episodes.** Whether it fits comfortably with full card YAML, or needs card summaries.

## High-level technical design

> *This illustrates the intended approach and is directional guidance for review, not implementation specification. The implementing agent should treat it as context, not code to reproduce.*

```mermaid
flowchart TD
    A[Run spec: targeted cards, N, k, background size, run period] --> G[Run guard: list_approved_cards]
    G --> C[Compatibility proposer: pairs/triples + p]
    C --> L[Coverage allocator: N slots with flags, settings, seeds]
    L --> S{For each slot}
    S --> Gen[Generator agent writes episode.py]
    Gen --> R[run_episode tool: sandboxed build + export]
    R --> Chk[Acceptance: oracle x detector x tags, all detectors]
    Chk -->|generator-fixable| Gen
    Chk -->|oracle/detector disagree| Q[Quarantine + card needs review]
    Chk -->|accepted| E[Episode store]
    E --> M[Merge: ID remap, run period, background]
    M --> F[Final all-detector check on merged data]
    F --> B[Bundle: observable/, investigator/, answer/, report]
    B --> Sc[Scoring: TMS alerts or investigator answers]
```

The bundle layout:

- `observable/`: customers, accounts, transactions and branches CSVs, plus `data_dictionary.md`. Only this folder goes to the TMS.
- `investigator/<episode_id>/`: the same tables cut to one episode, plus `candidates.md`, which describes the targeted and distractor cards in plain language.
- `answer/`:
  - `answer_key.csv`: episode_id, flag_id, label_source, card_version, detector_sha256, evidence_txn_ids, account_ids, customer_ids, window_start, window_end, variation_settings
  - `episodes.csv`
  - `evidence.csv`
- `scripts/`: one script per episode, plus its seed.
- `manifest.json`: format version, run spec, card versions and hashes, model, profile status.
- `report.md` and `report.html`: coverage, relaxations, quarantines, incidental labels, background summary.

## Implementation units

- [ ] **Unit 1: Run spec and coverage allocator**

**Goal:** Turn a run request into N reproducible episode slots.

**Requirements:** R6, R10, R23, R11

**Dependencies:** Plan 2026-11-09-001 merged (the `list_approved_cards` run guard)

**Files:**
- Create: `src/redflag_sim/stage_b/__init__.py`
- Create: `src/redflag_sim/stage_b/spec.py`: `RunSpec` and `Slot`, as frozen dataclasses with JSON round-tripping.
- Create: `src/redflag_sim/stage_b/allocate.py`
- Test: `tests/stage_b/test_allocate.py`, `tests/stage_b/test_spec.py`

**Approach:**
- `RunSpec` holds: targeted card IDs, distractors (all other approved cards), N, max flags per episode (3), k, background size, run period, run seed.
- A `Slot` holds: an opaque episode ID derived with `seeding.derive_effective_seed`, flags, requested settings per flag (by dimension name), and seed.
- The allocator takes the proposals from Unit 2 as input; it is a pure function.
- Stratified settings: split each dimension's range into as many strata as the flag has slots, and draw one point per stratum with named draws. Categorical `values` cycle through.
- Report the relaxations: k lowered, a pair dropped, max flags reduced.

**Execution note:** Implement test-first. The allocator is pure and constraint-heavy.

**Patterns to follow:** `seeding.py`; `world/draws.py` for named draws; `stage_a/sweep.py` for how dimensions and parameters link (`VariationDimension.param`).

**Test scenarios:**
- 10 episodes, 4 flags, k=2: each flag appears at least twice, and at least 2 slots have 2 or more flags.
- N smaller than the number of targeted flags: k relaxes to "some flags appear once, some not at all". The report names the flags left out.
- Each dimension's realized strata cover the whole range: the minimum stratum is near the low end and the maximum near the high end.
- The same spec and seed give identical slots. A different run seed gives different settings but the same flag counts.
- A pair proposed with probability ≥ 0.5 appears together at least once when N allows; one with probability < 0.5 is never forced.
- No slot pairs two flags whose interventions are known to conflict (see Unit 2).

**Verification:** The allocator meets the success-criteria constraints, or names its relaxation, on a matrix of N, flag count and k.

- [ ] **Unit 2: Compatibility proposer**

**Goal:** Propose which targeted flags make a coherent story together.

**Requirements:** R22, R25

**Dependencies:** Unit 1 (the slot model)

**Files:**
- Create: `src/redflag_sim/stage_b/compatibility.py`
- Create: `src/redflag_sim/stage_b/prompts/compatibility.md`
- Test: `tests/stage_b/test_compatibility.py`

**Approach:**
- A `CompatibilityProposer` protocol and a `ModelProposer`. Its input is the plain-language meaning of each targeted card and its source citation, never detectors.
- The output is pairs and triples with a rationale, a probability and a suggested shared-actor pattern, e.g. "same customer" or "the funnel account receives the structured deposits".
- Validation: unknown card IDs are dropped, and probabilities are clamped. If the reply is invalid after one retry, the result is "no proposals"; the run continues with single-flag and allocator-chosen pairs.
- Also returns pairs it judges incompatible, which the allocator avoids.

**Patterns to follow:** `intake/routing.py` (`TriageRouter`, `ModelRouter`, `parse_routing`, retries, untrusted-input wording).

**Test scenarios:**
- A scripted model reply with valid pairs is parsed. An unknown card ID is dropped; a probability above 1 is clamped.
- Two bad replies give empty proposals, and the run still proceeds.
- Isolation: the message the proposer receives contains no detector SQL and no example code.

**Verification:** Offline tests pass. A dry run on the two prototype cards proposes "structuring into a funnel account" as compatible.

- [ ] **Unit 3: Episode script contract and the `run_episode` tool**

**Goal:** A sandboxed way to build an episode script and get a generator-safe report back.

**Requirements:** R7, R8, R11, R26, R25

**Dependencies:** Unit 1

**Files:**
- Create: `src/redflag_sim/stage_b/episode.py`, which runs a script via `sandbox.run_script` (reusing the example driver approach) and measures realized settings per flag.
- Create: `src/redflag_sim/stage_b/_episode_driver.py`, unless the Stage A example driver can be reused as is.
- Create: `src/redflag_sim/stage_b/tools.py`, the CLI entry for the `run_episode` tool, as in `stage_a/tools.py`.
- Test: `tests/stage_b/test_episode.py`

**Approach:**
- The script contract is the same as examples: `build(settings=None) -> World` and `SEED`. It must use `evidence=<flag_id>` for each flag's interventions, and give every episode customer at least 6 months of history before the first window.
- `measure` and `realized_settings` run per flag on that flag's evidence rows only.
- The report includes:
  - invariant errors
  - missing evidence tags for a slot flag
  - tags for flags not in the slot
  - realized vs. requested settings for each flag
  - oracle failures per flag, as condition text, from `expected_verdict`
  - history-length violations
- Detector results are added in Unit 4. This unit stops at the build-and-measure half.

**Patterns to follow:** `stage_a/examples.run_example`, `realized_settings`, `settings_mismatches`; `stage_a/tools.run_example_report`; `world/measure.py`.

**Test scenarios:**
- A hand-written two-flag episode, structuring plus funnel on the same customer, builds. The settings for each flag are measured from that flag's tags only.
- A script that tags evidence with a flag not in the slot is reported.
- A missing flag tag is reported.
- An intervention conflict surfaces as a world error, not a crash.
- Less than 6 months of history before the first window is reported.
- The same script and seed run twice give byte-identical exports.
- The sandbox is enforced: a script reading `$HOME` fails under seatbelt mode.

**Verification:** Fixture episodes produce correct per-flag measurements, and error cases come back as readable report lines.

- [ ] **Unit 4: Acceptance checker (all detectors, three-party agreement)**

**Goal:** Decide accepted, repairable, quarantined or incidental for an episode.

**Requirements:** R9, R13

**Dependencies:** Unit 3

**Files:**
- Create: `src/redflag_sim/stage_b/accept.py`
- Test: `tests/stage_b/test_accept.py`

**Approach:**
- Run every card from `list_approved_cards` with `run_detector`, on a copy holding only `observable/`.
- Classify each hit:
  - **on-target:** an intended flag whose hit overlaps that flag's evidence
  - **off-target intended:** it cites only non-evidence transactions, e.g. prior history
  - **unintended:** a non-slot flag
- Apply the three-party rule from the key decisions:
  - generator-fixable failures produce feedback
  - oracle–detector disagreements produce a quarantine with a plain reason
  - for an unintended detector, run the other card's oracle over its cited transactions to decide whether an incidental label is possible
- The result object carries:
  - the generator-safe feedback, from a fixed vocabulary with no detector text
  - a fuller internal record for the report and audit

**Execution note:** Implement test-first, with planted cases for each outcome.

**Patterns to follow:** `stage_a/checks.overcitation_check`, `likely_mishandled`; `stage_a/sweep.py`, which compares verdicts.

**Test scenarios:**
- A clean single-flag episode is accepted.
- The intended detector is silent and the oracle says the conditions aren't met (e.g. a deposit is over the threshold): repair feedback names the condition in card language.
- The oracle says fire but the detector is silent: quarantine, with the card flagged. The feedback to the generator doesn't mention the detector.
- The detector fires only on prior-history transactions: an off-target failure, reported as "the red flag appears outside the tagged activity".
- A structuring detector fires on a funnel episode's cash deposits, and the structuring oracle confirms it on the cited transactions: the incidental label is recorded only after the repair attempts are exhausted (the attempt count is passed in).
- An unintended detector fires and the other card's oracle doesn't confirm: repair feedback.
- The generator-safe feedback never contains SQL keywords, the detector file name or the hash. Assert with a scan.

**Verification:** Every outcome branch is covered. A mutation (dropping the oracle check) fails at least one test.

- [ ] **Unit 5: Generator agent and repair loop**

**Goal:** Turn a slot into an accepted episode script, or a recorded failure.

**Requirements:** R7, R9

**Dependencies:** Units 3–4

**Files:**
- Create: `src/redflag_sim/stage_b/generator.py`: workspace preparation, the message, and a loop of up to 3 attempts.
- Create: `src/redflag_sim/stage_b/prompts/generator.md`: the world API reference, the script contract, history and realism rules, and the isolation note.
- Test: `tests/stage_b/test_generator.py`

**Approach:**
- The workspace holds the slot spec, the card YAML for the slot flags and a short world API guide (adapted from the example author prompt), plus feedback from earlier attempts.
- The tool is `run_episode`, with acceptance feedback appended.
- Each attempt starts by clearing stray files.
- Realism guidance: varied names, occupations and businesses; amounts consistent with the customer; red flag customers among ordinary activity; shared actors as proposed.
- Isolation: no detector files in the workspace and none on readable paths. The tool's output is the generator-safe feedback from Unit 4.

**Patterns to follow:** `stage_a/authors.author_examples`, `author_detector`, `_remove_stray_files`, `example_author_message`; `stage_a/backends.make_backend`.

**Test scenarios:**
- With a `ScriptedModel` that writes a fixture script on the first attempt, the result is accepted with 1 attempt recorded.
- A scripted model that fails twice and then succeeds is accepted on attempt 3. The feedback for each attempt appears in the next message.
- 3 failures give a failed slot with the reasons.
- Isolation: across all attempts, the messages received contain no detector SQL. The workspace listing contains no `detector.*`.
- Stray `detector.py` or extra files written by the model are removed before the next attempt.

**Verification:** The offline tests pass. One opt-in live run (not in the default pytest) produces an accepted two-flag episode for the prototype cards.

- [ ] **Unit 6: Background provider, merge and final check**

**Goal:** One run dataset: episodes plus background, with consistent IDs, verified as a whole.

**Requirements:** R9, R12, R13, R45 (hook), R11

**Dependencies:** Unit 4

**Files:**
- Create: `src/redflag_sim/stage_b/background.py`: a `BackgroundProvider` protocol, plus a default built on the `stage_a/tools.background_worlds` generators.
- Create: `src/redflag_sim/stage_b/merge.py`: ID remap, run-period alignment, branch table union, per-episode cuts.
- Modify: `src/redflag_sim/world/export.py`, if a shared helper is needed to write merged tables with the same column contract and tag-leak check.
- Test: `tests/stage_b/test_merge.py`, `tests/stage_b/test_background.py`

**Approach:**
- **ID remapping** is deterministic, from the run seed plus the episode ID plus the original ID. It is applied to every ID column, including `counterparty_account` for internal transfers.
- **Run-period alignment** shifts each episode by whole weeks, so weekdays and month positions stay meaningful. Shifting by months risks calendar edge cases (see the named-draw learning).
- **Answer key rows** are remapped the same way.
- **The final check** runs every detector on the merged `observable/`. Any new hit not explained by an accepted or incidental label fails the run with a report; it doesn't silently drop episodes.
- **The tag-leak scan** runs on every merged table.

**Patterns to follow:** `world/export.py` (`COLUMNS`, leak refusal); `stage_a/tools.background_worlds`.

**Test scenarios:**
- Merging two fixture episodes plus background gives unique IDs across all tables, and every foreign key still resolves.
- Evidence txn IDs in the answer key point to rows that exist in the merged transactions.
- Week-shifting keeps each transaction's weekday.
- The same run gives byte-identical merged CSVs.
- A planted interference case: two episodes reuse a counterparty name that a detector aggregates on. The final check reports it.
- A planted evidence tag in a memo makes the merge refuse.
- A per-episode cut contains only that episode's customers, accounts and transactions.

**Verification:** The merged bundle passes all invariants and the final check on a fixture run.

- [ ] **Unit 7: Run pipeline, bundle and report**

**Goal:** `run_stage_b(spec)` takes a spec all the way to a finished bundle, resumable per slot.

**Requirements:** R6, R13, R59 (profile status line), R11

**Dependencies:** Units 1–6

**Files:**
- Create: `src/redflag_sim/stage_b/pipeline.py`
- Create: `src/redflag_sim/stage_b/report.py`: `report.md` and `report.html`, the coverage table, relaxations, quarantines, incidental labels and failed slots.
- Create: `src/redflag_sim/stage_b/bundle.py`: the layout from the technical design, `manifest.json`, `data_dictionary.md` generated from `COLUMNS`, and `candidates.md`.
- Modify: `src/redflag_sim/cli.py`: a developer command `redflag-sim run` (cards, episodes, seed, out) for opt-in live runs.
- Test: `tests/stage_b/test_pipeline.py`, `tests/stage_b/test_bundle.py`

**Approach:**
- The order is: guard → proposals → allocation → slots (sequential; each slot's result is persisted as soon as it finishes, so a crash resumes) → merge → final check → bundle.
- Re-check the approved card hashes at the end. A card that changed mid-run fails the run.
- `candidates.md` lists the targeted and distractor cards by their plain meaning sentence; no IDs that appear in the answer key.
- The manifest records card versions and hashes, model, backend, seeds, and the format version `1`.

**Patterns to follow:** `stage_a/pipeline.run_stage_a` (result object, `app_managed` style flags); `app/evidence_pack.py` for zipping.

**Test scenarios:**
- A fake generator returning fixture scripts runs a 4-slot, 2-card spec end to end, and the bundle matches the layout.
- `observable/` has no answer files.
- Kill the process after slot 2, rerun: slots 1–2 aren't regenerated.
- A card hash changed mid-run fails the run with a clear message.
- The report lists one relaxation, one quarantine and one incidental label from planted cases.
- `candidates.md` contains no flag IDs; the answer key does.

**Verification:** A fixture run produces a complete bundle. The opt-in live CLI run (10 episodes × 2 prototype cards) completes, and its report shows the coverage met.

- [ ] **Unit 8: Scoring (TMS and investigator)**

**Goal:** Turn TMS alerts or investigator answers into recall, precision and F1 reports.

**Requirements:** R14, R15

**Dependencies:** Unit 7

**Files:**
- Create: `src/redflag_sim/stage_b/score.py`
- Modify: `src/redflag_sim/cli.py`: `redflag-sim score tms|investigator <bundle> <file>`
- Test: `tests/stage_b/test_score.py`

**Approach:**
- **TMS alert CSV:** a customer_id and/or account_id column, plus alert_date, plus an optional scenario column. Attribution follows the rule under "Resolved during planning".
- **TMS output:** recall per flag, recall per variation stratum of each dimension, episode-level detection, and unmatched alerts. Unmatched alerts are listed but don't count against anything.
- **Investigator answers:** JSON/CSV of `episode_id → [flag (by candidate name or ID), evidence_txn_ids]`.
- **Investigator output:** precision, recall and F1 per episode and macro-averaged, plus evidence overlap (Jaccard against the evidence for that flag).
- **Incidental labels** count as truth for the investigator. For the TMS they're reported separately and not added to targeted recall.

**Execution note:** Implement test-first, with hand-computed expected numbers.

**Test scenarios:**
- An alert on the evidence account inside the window credits the flag. An alert 40 days after the window doesn't (grace 30).
- An alert on a background customer is unmatched.
- An alert on an account shared by two flags credits both. The episode counts once in episode-level detection.
- An investigator who claims every candidate gets recall 1 and low precision.
- Evidence overlap is computed per flag.
- Malformed input files give readable errors, not tracebacks.

**Verification:** The scores on hand-built fixtures match the expected numbers exactly.

- [ ] **Unit 9: App integration (runs and results pages)**

**Goal:** A non-technical user can start a run, watch progress, download the right files and score results, entirely in the app.

**Requirements:** R27, R35, R14, R15

**Dependencies:** Units 7–8; the app from Plan 2026-11-09-001

**Files:**
- Modify: `src/redflag_sim/app/jobs.py`: a new kind `stage_b`, with progress per slot.
- Modify: `src/redflag_sim/app/store.py`: a `runs` table (id, spec, state, created, finished, summary) via the `SCHEMA` and `ADDED_COLUMNS` upgrade path.
- Modify: `src/redflag_sim/app/service.py`: `estimate_run`, `start_run(session, spec)`, `runs()`, `run_summary`, `run_download(kind)`, `score_run(session, run_id, kind, file)`.
- Modify: `src/redflag_sim/app/estimate.py`: a per-slot estimate × N × the expected attempts.
- Create: `src/redflag_sim/app/ui/pages/runs.py`: choose red flags (approved only, by meaning sentence), number of episodes and background size; see the estimate; start.
- Create: `src/redflag_sim/app/ui/pages/results.py`: progress, the report, downloads, score uploads.
- Test: `tests/app/test_runs_service.py`, `tests/app/test_runs_pages.py` (AppTest)

**Approach:**
- **Two separate downloads:**
  - **"Data for your monitoring system"**, which is `observable/` only.
  - **"Answer key — keep private"**, behind a confirmation that explains why it must not be loaded into the TMS.

  The investigator pack is a third download.
- All state-changing calls take a `Session`, as existing service calls do. Starting a run is refused while any targeted card isn't in `list_approved_cards`.
- Errors and quarantines are shown in plain language. "Needs review" links to that card's page.
- The audit trail records run start and finish, with card versions, hashes and model.

**Patterns to follow:** `app/service.start_stage_a`, `run_stage_a_job`, `estimate_stage_a`; `app/ui/pages/check.py` for job progress with `st.fragment(run_every=…)`; the AppTest page tests.

**Test scenarios:**
- Starting a run without a session is refused.
- Starting a run with a card whose detector hash changed is refused, with a plain message.
- An estimate is shown before start.
- Progress updates as slots finish (fake pipeline).
- The observable download zip contains no `answer/` path.
- The answer key download requires the confirmation.
- Uploading a malformed alerts file shows a readable error.
- A worker crash mid-run gets the standard crash message, and a restart resumes.

**Verification:** AppTest suites pass. A manual walk-through on the prototype cards (opt-in live) goes from start to downloaded bundle to scored dummy alerts.

## System-wide impact

- **Interaction graph:** Stage B reads the approved cards through `list_approved_cards`. A card edit after approval removes it from the guard, and runs refuse it. Card deletion during a run fails the run at the final hash check.
- **Error propagation:**
  - Slot failures are contained and reported.
  - Run-level failures (guard, final check, hash change) stop the run with a plain message, and keep the per-slot artifacts for diagnosis.
- **State lifecycle risks:**
  - Run rows and directories have one writer (the worker), written last.
  - Partially generated runs are resumable.
  - Delete-run removes the directory and rows together, and writes an audit row.
- **API surface parity:** the developer CLI (`run`, `score`) and the app service share `pipeline.run_stage_b` and `score.py`, with no separate logic.
- **Integration coverage:** the merged-data final check, crash-resume and the download separation can't be proven by unit tests alone. Cover them with the fixture end-to-end test and the opt-in live run.

## Risks and dependencies

- **Plan 2026-11-09-001 must merge first.** Stage B depends on the run guard, the jobs and the oracle from that branch.
- **Generator cost and latency.** 10 episodes × up to 3 attempts × an agent loop is the most expensive job in the app. Mitigations: estimate first, sequential slots with resume, per-slot persistence, and a cap on the number of episodes per run in v1 (default 25).
- **Quarantines on boundary settings.** The stratified sampler places some settings near card thresholds, where card semantics are subtlest (see the funnel c4 learning). This is by design, since it is where TMS misses happen. Quarantines must be explained well in the report, and flagged cards fed back into Stage A review.
- **Interference only visible after merging.** Mitigated by the final check, and by the generator prompt's guidance on distinct counterparties.
- **Incidental labels could hide generator sloppiness.** Mitigated: they're only allowed after the repair attempts are exhausted and with oracle confirmation, and they're counted and shown in the report.

## Documentation and operational notes

- Update `docs/architecture.md`: the Stage B flow, the bundle layout, the acceptance rule, incidental labels and the scoring contract.
- Update `docs/user_guide.md`: running a test, which file goes to the TMS, keeping the answer key private, uploading alerts.
- Update the answer key section of `docs/architecture.md` to match `answer_key.csv`, including the new columns.
- Run `/ce:compound` after the first live run, especially on generator behavior and quarantine causes.

## Sources and references

- **Origin document:** [docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md](../brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md)
- **Related requirements:** [docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md](../brainstorms/2026-11-10-red-flag-type-coverage-requirements.md) (R45, R59)
- **Predecessor plan:** [docs/plans/2026-11-09-001-feat-guided-card-approval-local-app-plan.md](2026-11-09-001-feat-guided-card-approval-local-app-plan.md)
- **Companion plan:** [docs/plans/2026-11-11-002-feat-red-flag-type-coverage-plan.md](2026-11-11-002-feat-red-flag-type-coverage-plan.md)
