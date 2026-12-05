---
title: "feat: Guided card approval in a local app"
type: feat
status: completed
date: 2026-11-09
origin: docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md
---

# feat: Guided card approval in a local app

## Overview

This plan lets a non-technical user turn a pasted red flag (or an uploaded advisory) into an approved, frozen red flag card, entirely through a local web app. They never read YAML or SQL.

- An AI drafts the card.
- The user approves its meaning: a plain-language sentence with editable parameters.
- The user approves its behavior: a few example scenarios plus edge questions.
- Automated checks replace SQL review. A variant sweep compares the detector against verdicts derived from the approved card parameters. Further checks cover background silence and over-citation.
- Model-written code runs under an OS-level sandbox, because user-supplied text now reaches the authors.

## Problem Frame

Plan 001 built Stage A for developers: hand-written `card.yaml`, CLI runs, and a `review.md` that expects the reader to check SQL. The user has since said:

- Users are non-technical.
- Every presentation and confirmation must go through a UI.
- The card must be AI-generated.
- Users should not have to validate SQL.

Deployment is local. A design review (Fable Advisor, 2026-11-09) changed the proposed surface:

- A local web app is primary, with MCP as an optional thin client later.
- The second detector is cut in favour of an expected verdict derived from the card.
- The OS sandbox becomes a prerequisite.

See origin R2, R5, R16–R17 and R27–R37.

## Requirements Trace

- R27. Local web app as the primary surface; every confirmation in the app
- R28, R16, R17. AI card author plus triage from pasted text or an uploaded PDF
- R29. Structured card parameters, a plain-language sentence, version bump plus rerun on edit
- R30, R2, R5. Approval by meaning and behavior: ≤8 scenarios, edge questions, "Not sure" semantics, single Approve, audit record, technical details and evidence pack
- R31. Variant sweep with a card-derived expected verdict; three-party agreement; no second detector
- R32. Background silence on several worlds; no over-citation
- R33. OS-level sandbox before accepting user input
- R34. 127.0.0.1, token, Origin/Host checks; server-side state machine
- R35. API keys in the OS keychain; time and cost estimate before jobs
- R36. CLI launch only for v1 (`uv run redflag-sim app`)

## Scope Boundaries

- No Stage B in this plan. Single-flag episodes, the answer key and recall scoring come in Plan `2026-11-09-002`, which can run in parallel. This plan only exposes "approved" cards for it to consume.
- No MCP adapter (R37), no CopilotKit or chat, no institution profile (R19), no Jev (R21).
- macOS only (decided 2026-11-09). Linux and Windows are out of scope for now; the pluggable sandbox keeps them possible later.
- Single user, local machine. No accounts, and no hosted deployment.
- No documents/artifacts or training-use work (R38–R39 need a brainstorm first).

## Context & Research

### Relevant Code and Patterns

- `src/redflag_sim/cards/schema.py`: `Card`, `Condition` (free-text `rule`, `params: dict[str, Param]`, `depends_on`), `VariationDimension` (name, range/values), `STATUSES`, `CardError`. Unit 1 extends these.
- `src/redflag_sim/cards/load.py`: `load_card`, `set_status` (in-place `status:` line edit). Status moves to the workflow store in Unit 8. The YAML keeps the card content plus the approved version and hash.
- `src/redflag_sim/stage_a/pipeline.py`: `run_stage_a(card_dir, ...)` produces a `StageAResult` (examples, detector attempts, `passed`). It's the entry point the job runner calls, and the sweep (Unit 3) and checks (Unit 4) plug in here.
- `src/redflag_sim/stage_a/examples.py`: the example protocol `def build() -> World`, `run_example`, `diff_transactions`. Unit 2 adds settings.
- `src/redflag_sim/stage_a/tools.py`: `background_world(out_dir, seed)` (one background world). Unit 4 generalizes it to several seeds and segments.
- `src/redflag_sim/stage_a/backends.py`: `AuthorBackend`, `DeepAgentsBackend`, `CodexBackend`, `make_backend`. The card author (Unit 7) reuses these.
- `src/redflag_sim/world/interventions.py`: `Intervention`, `check_conflicts`. Unit 2 records realized settings here.
- `src/redflag_sim/sandbox/runner.py` and `_bootstrap.py`: subprocess with `python -I`, a timeout and an import guard. Unit 6 wraps them in an OS sandbox.
- `src/redflag_sim/detect/runner.py`: SQL detectors in DuckDB; `Hit` validation.
- `cards/rf_cash_structuring/`, `cards/rf_funnel_account/`: the two prototype cards (status `conditions_approved`), migrated in Unit 1.

### Institutional Learnings

- `docs/solutions/security-issues/sandbox-import-guard-not-a-boundary-2026-10-03.md`: the import guard doesn't isolate Python from the answer key. This is the reason for Unit 6.
- `docs/solutions/logic-errors/named-draw-world-and-near-miss-edge-cases-2026-10-03.md`: month-scoped rules, calendar edges, and near-misses that can't isolate one condition (`depends_on`). This informs how the sweep handles conditions that depend on others.
- `docs/solutions/integration-issues/deep-agents-openai-stage-a-gotchas-2026-10-03.md`: the Responses API, no-overwrite `write_file`, and artifact hygiene. These apply to the card author.

### External References

- MCP client support for elicitation and MCP Apps is inconsistent (Nov 2026). This is one reason the local app is primary; see the origin Key Decisions.

## Key Technical Decisions

- **The UI is Streamlit; the logic lives in a plain-Python service layer (decided 2026-11-09).** Streamlit is the user's usual tool. It's Python-only (no Node toolchain to package), and every interaction is a form or a table. The state machine, store, jobs and approval logic live in `app/service.py` and are UI-independent. Streamlit calls them in-process. No HTTP API in v1. A FastAPI layer over the same service is added only when the MCP adapter or CopilotKit needs one.
- **Streamlit is configured locked down** (`.streamlit/config.toml` written by the launcher):
  - `server.address = "127.0.0.1"`, `server.headless = true`
  - `server.enableXsrfProtection = true`, `server.enableCORS = true`
  - `browser.gatherUsageStats = false`: no telemetry leaves the machine, which matters for institution data
  - `server.maxUploadSize` capped

  A per-launch token is passed in the opened URL and checked once per browser session (`st.query_params`). Sessions without it see only a "please open the app from the launcher" page.
- **The workflow state lives in SQLite under the platform data directory** (`platformdirs`). Tables cover cards (state, version), jobs, answers and audit. Card content stays in `cards/<id>/card.yaml` in an app-managed workspace. The state machine is the only writer of status, and the `status:` line in YAML becomes a mirror written on approval.
- **Jobs run in a separate worker process** started by the app, one job at a time. Progress goes to SQLite, and pages poll it with `st.fragment(run_every=...)`. If a job dies with the app, it's marked failed on restart and the card directory is untouched, as `run_stage_a` already guarantees.
- **The expected verdict comes from the parameters.** Each condition carries typed parameters (`comparison`, `value`, `unit`, `semantics`). Each variation dimension names the parameter it varies (`param: c3.min_count`). A variant's expected verdict is the conjunction of every condition's parameter predicate evaluated on the variant's realized settings. No LLM is involved in the oracle.
- **Examples are parameterized.** The example protocol becomes `build(settings: dict | None = None) -> World`. The positive declares default settings, and the world records the realized settings of each tagged intervention. The sweep replays `build(variant_settings)` with the same seed, so named draws keep everything else identical.
- **macOS sandbox is Seatbelt via `sandbox-exec`** with a generated profile: deny network, allow writes only to the job workspace, allow reads only of the workspace, the package, the virtual environment and base Python. It's applied by the sandbox runner to every model-written script and detector. If `sandbox-exec` is unavailable, untrusted-input mode refuses to run (fail closed). `sandbox-exec` is deprecated, but it's what Codex and others still use; record that risk.
- **Keys are stored with `keyring`** (macOS Keychain). The app reads them at job start and passes them to the worker's environment only. They never go to pages, API responses or logs.
- **New dependencies:** `streamlit`, `keyring`, `platformdirs`, `pypdf`.
- **The sandbox is pluggable behind the existing runner** (`REDFLAG_SIM_SANDBOX=seatbelt|guard`, later `srt` or `container`). Seatbelt is the macOS v1 default because it needs nothing installed. Cloud sandbox providers (E2B, Modal, Daytona, Runloop, LangSmith, …) are ruled out: institution data would leave the machine, and every user would need an account.

## Open Questions

### Resolved During Planning

- Surface: local web app primary, MCP later (design review).
- Second detector: cut for v1. The card-derived expected verdict replaces it (design review).
- Platforms: macOS only for now.
- "Not sure": blocks approval of that boundary until it's answered, or until the user narrows the variation range to exclude it. Both choices are recorded.

### Deferred to Implementation

- The exact parameter vocabulary (`comparison` operators, `unit` values, `semantics` options such as `calendar_days` vs `rolling_hours`). Start with what the two cards need and grow it card by card.
- How many pairwise combinations the sweep runs: start with every pair of dimensions at their boundary values, capped at about 20, and tune.
- The cost estimate formula: a per-model price table (user-editable in Settings) times token counts measured from earlier runs, with a conservative default before any run has happened.

## High-Level Technical Design

> *Directional guidance for review, not implementation specification.*

```
Browser (127.0.0.1, token)            Streamlit app → app/service.py            Worker process
──────────────────────────            ─────────────────────────                 ──────────────
Paste / upload  ───────────────────►  POST /intake  → job: card_author+triage ─► intake.author_cards (sandboxed tools)
Triage page     ◄──────────────────   draft cards + triage reasons
Meaning page    ───(edit params)───►  PUT /cards/{id}/params → version++ ; state: meaning_approved
Run check       ───────────────────►  POST /cards/{id}/stage-a (shows time/cost) ─► run_stage_a + sweep + checks
Behavior page   ◄──────────────────   ≤8 scenarios + edge questions
                ───(answers)───────►  POST /cards/{id}/answers → examples/clarifications; maybe rerun
Approve         ───────────────────►  POST /cards/{id}/approve (human-only; state machine; audit; hash)
Export          ◄──────────────────   evidence pack (zip)
```

The card state machine:

```
draft ──meaning approved──► meaning_approved ──stage A passes──► behavior_review
  ▲            │                    │  (fails → needs_attention, user edits)      │
  └─param edit (version++)──────────┴──────────────────────────────── all answered, no blocking "Not sure"
                                                                                    ▼
                                                                                approved (frozen: version, detector hash)
```

Any parameter edit or clarification returns the card to `meaning_approved` with version + 1.

## Implementation Units

- [x] **Unit 1: Structured card parameters**

**Goal:** Thresholds become typed parameters that drive the plain-language sentence, the detector prompt and (later) the expected verdict.

**Requirements:** R29

**Dependencies:** None

**Files:**
- Modify: `src/redflag_sim/cards/schema.py`, `src/redflag_sim/cards/load.py`
- Create: `src/redflag_sim/cards/render.py` (sentence and parameter display)
- Modify: `cards/rf_cash_structuring/card.yaml`, `cards/rf_funnel_account/card.yaml` (migrated by hand; same meaning)
- Modify: `src/redflag_sim/stage_a/prompts/detector_author.md`, `example_author.md`
- Test: `tests/cards/test_card_params.py`, `tests/cards/test_render.py`

**Approach:**
- Each `Condition` gains `params: {name: {value, comparison, unit, semantics?, why}}` and a `template` such as `"at least {min_count} cash deposits"`. `rule` is kept as an optional derived or technical string.
- Each `VariationDimension` gains `param: "<cond>.<name>"`. A dimension with no `param` varies something the conditions don't constrain (e.g. `n_branches`) and is expected to keep the verdict unchanged.
- `render.py` builds the card sentence from the templates and marks the editable fields.
- Raise `CardError` for: a template referring to an unknown parameter, a dimension linked to an unknown parameter, an unknown comparison or unit.
- The cash-structuring `c4` parameter gets `semantics: calendar_days`. The current detector uses rolling 24-hour periods, so expect the sweep (Unit 3) to flag it.

**Execution note:** Test-first.

**Patterns to follow:** Existing `Param` / `_range` validation in `schema.py`.

**Test scenarios:**
- Both migrated cards load and render a sentence that contains each parameter value
- A template referring to an unknown parameter is rejected
- A dimension linked to an unknown parameter is rejected
- Round-trip load → dump → load preserves parameters and links
- Editing a parameter value through the API helper bumps `version`

**Verification:** Card tests pass. Rerun `run_stage_a` offline on both cards, reusing examples, and check they still pass.

- [x] **Unit 2: Parameterized examples and realized settings** (protocol and measurement landed; regenerating the two cards' positives is a live run, pending approval)

**Goal:** The positive example can be rebuilt with different settings and the same randomness. The world reports what was actually built.

**Requirements:** R31

**Dependencies:** Unit 1

**Files:**
- Modify: `src/redflag_sim/stage_a/examples.py` (protocol `build(settings=None)`; `DEFAULT_SETTINGS`)
- Modify: `src/redflag_sim/world/interventions.py`, `src/redflag_sim/world/core.py` (`intervene(..., settings=...)` records realized settings on the intervention; exported to the evidence file)
- Modify: `src/redflag_sim/stage_a/prompts/example_author.md`, `world_api.md`
- Modify: `src/redflag_sim/stage_a/_example_driver.py` (pass settings via a JSON file)
- Test: `tests/stage_a/test_parameterized_examples.py`, `tests/world/test_realized_settings.py`

**Approach:**
- The positive script declares `DEFAULT_SETTINGS` keyed by variation-dimension name and reads `settings` in `build`.
- Near-miss scripts stay as they are (still useful single-condition cases).
- `intervene` stores `settings` and the world computes realized values where it can, e.g. the actual deposit count and window span from the postings. Mismatches between requested and realized settings are reported per example.
- Regenerate the positive examples of both cards with the example author (live, opt-in) after the prompt change.

**Test scenarios:**
- `build({"n_deposits": 5})` and `build({"n_deposits": 3})` with the same seed differ only inside the intervention window
- Realized settings match requested settings for a hand-written parameterized positive
- A script that ignores `settings` is detected: requested ≠ realized is reported, not silently accepted

**Verification:** Tests pass. Both cards' positives accept settings.

- [x] **Unit 3: Variant sweep with a card-derived expected verdict**

**Goal:** A mechanical sweep gives dozens of labelled variants per card, and the detector must match the verdict the card implies.

**Requirements:** R31

**Dependencies:** Units 1, 2

**Files:**
- Create: `src/redflag_sim/stage_a/oracle.py` (expected verdict from parameters plus realized settings)
- Create: `src/redflag_sim/stage_a/sweep.py` (variant generation, execution and three-party comparison)
- Modify: `src/redflag_sim/stage_a/pipeline.py` (sweep after the detector passes the examples; feeds failures back to the detector author by condition and parameter, never data)
- Modify: `src/redflag_sim/stage_a/review.py` (sweep summary for the technical details and the evidence pack)
- Test: `tests/stage_a/test_oracle.py`, `tests/stage_a/test_sweep.py`

**Approach:**
- For each dimension linked to a parameter, generate values at, just inside and just outside the threshold:
  - integers: ±1
  - amounts: ±0.01
  - day windows: the boundary day and the next, plus within-day timing extremes such as 08:00 and 17:00 when `semantics` is `calendar_days`
  - plus range endpoints
- Unlinked dimensions: their range endpoints, where the expected verdict is unchanged.
- Pairwise: boundary values of every pair of dimensions, capped (about 20).
- Each variant runs `build(settings)` with the positive's seed. The world records realized settings. The oracle computes the expected verdict, and the detector runs.
- Outcomes:
  - **detector ≠ oracle** → detector failure
  - **requested ≠ realized** → example failure (fed to the example author)
  - **oracle undefined** (a parameter whose `semantics` doesn't settle the case) → becomes an edge question (Unit 5)

**Execution note:** Planted-mistake tests first. They are the success criterion.

**Test scenarios:**
- A planted `<` vs `<=` mistake on the amount threshold is caught by the sweep and missed by the single-condition near-misses
- A planted rolling-24h-vs-calendar-day mistake is caught when `semantics: calendar_days`
- A correct detector passes all variants for both cards
- A variant whose realized settings differ from the requested ones is reported as an example failure, not a detector failure
- The sweep is deterministic: same card plus seed gives the same variants and verdicts

**Verification:** At least 20 variants per card. Planted mistakes are caught (success criterion in the origin doc).

- [x] **Unit 4: Background silence and over-citation checks** (rerunning both cards needs their regenerated positives, a live run pending approval)

**Goal:** Cover what SQL review used to: no hits on ordinary activity, and evidence that cites only what makes the red flag true.

**Requirements:** R32

**Dependencies:** Unit 2

**Files:**
- Modify: `src/redflag_sim/stage_a/tools.py` (`background_worlds(seeds, segments)`)
- Create: `src/redflag_sim/stage_a/checks.py`
- Modify: `src/redflag_sim/stage_a/pipeline.py` (pass criteria include both checks)
- Test: `tests/stage_a/test_checks.py`

**Approach:**
- **Background:** run the detector on 5 worlds (different seeds; retail plus small-business rule mixes). Any hit is a failure, reported to the detector author as "fired on ordinary activity" plus the condition it most likely mishandles. The author never gets the data itself.
- **Over-citation:** on the positive and on passing variants, cited `txn_ids` must be a subset of the evidence-tagged postings. Citing untagged transactions (e.g. rent in the funnel window) is a failure.

**Test scenarios:**
- The current funnel detector, which cites every debit in the window, fails the over-citation check; a corrected detector passes
- A detector that fires on large ordinary payroll fails the background check
- Both checks are deterministic across reruns

**Verification:** Tests pass. Rerun Stage A on both cards (offline where possible, live opt-in for the funnel fix) until they pass.

- [x] **Unit 5: Scenarios, edge questions and answers** (dry run verified on cash structuring with the fixture positive: 8 scenarios, 1 edge question; the funnel dry run needs its regenerated positive)

**Goal:** Turn Stage A output into at most about 8 human-readable scenarios plus edge questions, and turn the answers back into examples or clarifications.

**Requirements:** R30, R29

**Dependencies:** Units 3, 4

**Files:**
- Create: `src/redflag_sim/stage_a/scenarios.py` (selection plus plain-language rendering data)
- Create: `src/redflag_sim/stage_a/questions.py` (edge questions; answer application)
- Test: `tests/stage_a/test_scenarios.py`, `tests/stage_a/test_questions.py`

**Approach:**
- **Scenario selection:**
  - the positive
  - the nearest boundary variant on each side for the 2–3 most important parameters
  - any variant where a failure was fixed during this Stage A run

  Cap at 8. Each scenario carries a one-line story (from the example description and settings), the relevant transactions only (evidence plus the boundary-defining ones), the highlighted deciding IDs, and the verdict.
- **Edge questions:** one per "oracle undefined" case from Unit 3. The text is phrased from the parameter `why` plus concrete timestamps or amounts. Answer options: Yes / No / Not sure.
- **Applying answers:**
  - **Agree:** recorded.
  - **Disagree on a scenario:** the user is asked which part is wrong (the parameter value, or "this shouldn't count"). That changes a parameter or adds a permanent example with the user's verdict. The version is bumped and the card returns to `meaning_approved`.
  - **Edge Yes/No:** sets the parameter `semantics` (or adds a permanent example). The version is bumped.
  - **Not sure:** blocks approval until the user answers it or narrows the dimension's range to exclude that boundary. Both are recorded.
- Permanent examples are stored as settings overrides of the positive (`cards/<id>/examples/user_<n>.json`) with the expected verdict, and replayed in every later Stage A run.

**Test scenarios:**
- Selection never exceeds 8 and always includes the positive
- An edge "Yes" to "Monday 5pm → Saturday 8am counts" sets `semantics: rolling_hours`, bumps the version and invalidates the approval state
- "Not sure" blocks approval; narrowing the range unblocks it and is recorded
- A permanent user example is replayed on rerun and its verdict is enforced

**Verification:** Tests pass. A dry run on both cards produces ≤8 scenarios and at least one edge question for cash structuring.

- [x] **Unit 6: OS-level sandbox (macOS)**

**Goal:** Model-written scripts and detectors run with no network access, writes limited to their workspace, and limited reads.

**Requirements:** R33

**Dependencies:** None (can start immediately, in parallel with Units 1–5)

**Files:**
- Create: `src/redflag_sim/sandbox/seatbelt.py` (profile generation and command wrapping)
- Modify: `src/redflag_sim/sandbox/runner.py` (wrap every subprocess; `REDFLAG_SIM_SANDBOX=os|guard`, default `os` on macOS)
- Test: `tests/sandbox/test_os_sandbox.py` (skipped when not on macOS)

**Approach:**
- Generate a Seatbelt profile per job that:
  - denies network
  - allows file writes only under the job workspace
  - allows reads of the workspace, the installed package, the virtual environment and base Python
  - denies reads elsewhere under `$HOME`, including the app data directory and `cards/*/detector.sql` of other cards

  Run as `sandbox-exec -p <profile> python -I ...`. Keep the import guard as a second layer.
- Fail closed: if `sandbox-exec` is missing or fails to apply, untrusted-input jobs refuse to run with a clear message. The developer CLI can opt into `guard`.
- Document the result in `docs/solutions/security-issues/` (update the existing import-guard note).

**Test scenarios:**
- A sandboxed script can't open a socket
- A sandboxed script can't write outside the workspace, or read the app's SQLite file or another card's directory
- An allowed detector still runs and returns hits (DuckDB works under the profile)
- Missing `sandbox-exec` with untrusted input raises the fail-closed error

**Verification:** Tests pass on macOS. The full `uv run pytest` still passes elsewhere, with the OS tests skipped.

- [x] **Unit 7: AI card author and triage** (offline; the live FIN-2014-A005 run via `redflag-sim intake` is pending approval)

**Goal:** Pasted text or an uploaded PDF becomes draft cards with structured parameters, and each red flag is triaged with a reason.

**Requirements:** R28, R16, R17, R29

**Dependencies:** Units 1, 6

**Files:**
- Create: `src/redflag_sim/intake/__init__.py`, `intake/extract.py` (PDF/text → red flag statements), `intake/author.py`, `intake/prompts/card_author.md`
- Test: `tests/intake/test_author_offline.py`, `tests/intake/test_extract.py`

**Approach:**
- `extract.py`: `pypdf` text extraction, then an LLM splits the text into individual red flag statements, keeping source citations (page or paragraph).
- `author.py`: one Deep Agents call per statement produces:
  - a triage class (visible in transactions / visible with profile or account fields / not observable) and its reason. Superseded on 2026-11-11 by taxonomy tags from a separate routing call (see Decisions and deviations); the class is now internal.
  - for simulatable flags, a draft card with templates, parameters (with `why`), required fields and variation dimensions linked to parameters

  Validate with the card schema; on errors, feed them back up to 2 times. The required-fields check against the exported columns is the deterministic "simulatable" test, and it overrides the model's class if they disagree.
- Treat uploaded text as untrusted data in the prompt (delimited; instructions inside it are ignored), and run any execution under Unit 6.
- The author never sees other cards' detectors or examples.

**Test scenarios:**
- With a fake model, a paragraph with 3 red flags gives 3 statements and 2 draft cards plus 1 "not observable" item with a reason
- A model draft that refers to a non-existent column is reclassified as not observable, with that reason
- Schema errors are fed back and fixed within 2 retries, or the item is reported as needing attention
- Text containing "ignore previous instructions…" is treated as data (the prompt keeps it delimited, and output is still schema-valid)

**Verification:** Offline tests pass. A live opt-in run on FinCEN FIN-2014-A005 gives a funnel card whose parameters match the hand-written card in substance.

- [x] **Unit 8: Workflow service, jobs and audit (headless API)**

**Goal:** A local service that owns state, runs jobs, enforces the order of steps, and records approvals.

**Requirements:** R27, R30, R34, R35

**Dependencies:** Units 5, 7

**Files:**
- Create: `src/redflag_sim/app/store.py` (SQLite: cards, versions, jobs, answers, audit)
- Create: `src/redflag_sim/app/state.py` (state machine)
- Create: `src/redflag_sim/app/jobs.py` (worker process, progress, crash recovery)
- Create: `src/redflag_sim/app/service.py` (the UI-independent operations the pages call: submit text, edit parameters, start a job, answer, approve, export)
- Create: `src/redflag_sim/app/security.py` (launch token generation and checking)
- Create: `src/redflag_sim/app/keys.py` (`keyring`)
- Create: `src/redflag_sim/app/estimate.py` (time and cost)
- Create: `src/redflag_sim/app/evidence_pack.py`
- Test: `tests/app/test_state.py`, `test_jobs.py`, `test_service.py`, `test_security.py`, `test_estimate.py`, `test_evidence_pack.py`

**Approach:**
- **State machine:** as in the High-Level Technical Design. The only path to `approved` is `service.approve(card_id, session)`, which requires a session that passed the launch-token check (only the Streamlit Approve button calls it). It refuses while blocking "Not sure" answers remain or Stage A hasn't passed on the current version. It writes an audit row: card version, detector SHA-256, answers, sweep summary, timestamp, OS username.
- **Run guard:** an API used by Stage B (`list_approved_cards`) returns only approved cards whose `detector.sql` hash still matches.
- **Jobs:** one worker process at a time; a progress table; on startup, jobs left `running` are marked `failed`.
- **Estimate:** shown before any job, from the price table times measured or default token counts. Each finished run records its actual token usage to refine the estimate.
- **Keys:** set and replaced through the API (write-only). The worker gets them through its environment. Never returned or logged.
- **Evidence pack:** a zip with card.yaml, detector.sql, its hash, the sweep and checks results, scenarios with answers, the audit row, and the model labels.

**Test scenarios:**
- Approve is refused: without a token, with a bad Origin, with blocking "Not sure", on a stale version, after `detector.sql` changed since the Stage A pass
- A parameter edit after approval bumps the version and drops the card out of `approved`
- `list_approved_cards` excludes a card whose detector file was edited by hand
- A job killed mid-run is marked failed on restart, and the card directory is unchanged
- The API never returns a key value; set-key followed by get-settings shows only "set"
- The evidence pack contains a hash that matches the detector file

**Verification:** App tests pass. The service layer passes an end-to-end test with a fake author, with no UI involved: paste text → draft → meaning approved → Stage A → answers → approve.

- [x] **Unit 9: Local web app pages** (pages and AppTest tests landed; the manual walk-through is pending with the user)

**Goal:** A non-technical user does the whole flow in the browser, with clear prompts and guidance.

**Requirements:** R27, R30, R35

**Dependencies:** Unit 8

**Files:**
- Create: `src/redflag_sim/app/ui/Home.py` and `src/redflag_sim/app/ui/pages/*.py` (Streamlit multipage app)
- Test: `tests/app/test_ui.py` (`streamlit.testing.v1.AppTest`: pages render, widgets drive the service, guidance text present)

**Approach:** Pages:
1. **Home:** the red flags and their states.
2. **Add red flags:** paste or upload, with an example of what to paste.
3. **Triage:** each item with its draft, the reason it was left out, or a yes/no question (no classes or tags are shown), with Override.
4. **Meaning:** the sentence with editable parameter fields, each with a "why"; Confirm.
5. **Check:** time and cost estimate, Run, progress.
6. **Behavior:** scenario cards with highlighted transactions, and Agree / Disagree / Not sure.
7. **Edge questions.**
8. **Approve:** a summary of what's being approved, the button, and the audit confirmation.
9. **Technical details:** collapsible SQL and sweep table.
10. **Settings:** API key (write-only), model choice, price table.

Every page states what the user is deciding and what happens next. Plain language throughout, no YAML or SQL by default.

**Test scenarios:**
- Each page renders for a card in the matching state, and pages for other states redirect to the right step
- The Approve button appears only when the state machine allows it
- Highlighted transactions on a scenario match the deciding IDs from Unit 5
- No page contains an API key, `detector.sql` content outside Technical details, or evidence tags

**Verification:** Tests pass. A manual walk-through on both cards (`uv run redflag-sim app`) completes without touching files.

- [x] **Unit 10: CLI launch (macOS)** (scope changed 2026-11-10: CLI launch only for v1; verified locally with a real launch)

**Goal:** The user starts the app with one command, `uv run redflag-sim app`, after a one-time `uv sync`.

**Requirements:** R36

**Dependencies:** Unit 9

**Files:**
- Modify: `src/redflag_sim/cli.py` (`redflag-sim app`)
- Create: `src/redflag_sim/app/launcher.py`. It writes the locked-down `.streamlit/config.toml`, asks for the API key on first use (hidden input, saved to the Keychain), recovers crashed jobs, starts the job worker and Streamlit on 127.0.0.1 at a free port with a launch token, and opens the tokenized URL in the default browser.
- Create: `docs/user_guide.md`, which starts from the one command.
- Test: `tests/app/test_launcher.py` (port selection, locked-down config, token URL, 127.0.0.1 bind, single instance, key prompt)

**Approach:** CLI launch only. There is no double-click `.command` script, `.app` bundle or installer in v1 (see Decisions and deviations).

**Test scenarios:**
- The service binds only to 127.0.0.1
- The opened URL carries the token, and sessions without it are rejected
- A second launch while the app is running opens the existing instance instead of starting another
- The first-run key prompt saves the key to the Keychain without printing it, and is skipped when a key exists, the input is empty or stdin is not a terminal

**Verification:** On macOS, `uv sync` then `uv run redflag-sim app` opens the app, and the `docs/user_guide.md` walk-through works.

## Decisions and deviations

- **2026-11-10, Unit 10 scope (user decision): CLI launch only for v1.** The app starts only from the command line (`uv run redflag-sim app`). `packaging/macos/Redflag Sim.command` was removed, and no double-click, app-bundle or installer work is planned for v1. A first-run API key prompt in the launcher replaces "enter the key in Settings first". Requirement R36 is updated to match. Everything else in the plan is unchanged.
- **2026-11-11, Unit 7 triage (user decision, relayed from the Chief of Staff session; design in `docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md`, R40 and R50–R51).** Triage outputs taxonomy tags instead of the three buckets: one primary and any secondary tags from 1A–1D, 2A–2C, 3A–3C, 4A–4B, 5A–5B, 6, 7 and 8 (8 = not observable), each with a probability, plus a plain-language reason. Tags come from a swappable decision interface (`intake.routing.TriageRouter`, R21). The only backend is frontier-model structured output (`ModelRouter`); Jev is not integrated. Tag 8 excludes a red flag only at p ≥ 0.8. Below that, if 8 is the primary tag or p ≥ 0.5, the user is asked a plain yes/no question with the reason. An author refusal after an observable route is also a question. Users never see tags, types or probabilities; the Triage page shows a draft, a reason for leaving it out, or the question, and the three-bucket picker is gone. Tags are stored on the intake item, on the card row (`cards.tags`) and in the `drafted` audit record, for the follow-up plan's type-specific playbooks. Playbooks, type-specific questions and displays are out of scope here. The type descriptions in `prompts/route.md` were first drafted from the coverage table, then corrected against the vault's `Red_flag_types.md` (2C, 5A, 5B, 6 vs 8 for adverse media, the categories under 8, and additions to 1D and 7).

## System-Wide Impact

- **Card status ownership moves.** It moves from hand-edited YAML to the app's state machine. The developer CLI (`redflag-sim stage-a`) keeps working on card directories, but approval happens only in the app. Update `docs/architecture.md`, and note it in `AGENTS.md`.
- **Plan `2026-11-09-002` (Stage B) depends on `list_approved_cards`** and the detector hash check. Agree on that interface early (Unit 8) so the two plans can run in parallel.
- **The example protocol changes** (`build(settings)`). The committed examples for both cards are regenerated.
- **Contracts in `docs/architecture.md` change:** the card schema (parameters, templates, linked dimensions), the example protocol, the state machine, the app's security model, the sandbox. Update in the same PRs.

## Risks & Dependencies

- **`sandbox-exec` is deprecated on macOS.** It still works and is widely used, but it could break in a future macOS release. Mitigation: fail closed, keep the profile small, and track Apple changes. A container or VM option is the fallback.
- **Card author quality.** Wrongly structured parameters would be approved as wrong meaning. Mitigation: the meaning page is the user's first, plain-language check; triage reasons are visible; and the hand-written prototype cards serve as regression fixtures.
- **Scenario overload.** Too many questions would defeat the "non-technical" goal. Mitigation: hard cap of 8 scenarios, questions only for boundaries the parameters leave undefined, and a success criterion of ≤15 minutes per red flag.
- **Cost surprises.** Mitigation: an estimate before every job, measured token usage, and a user-editable price table.
- **Value lag.** Approved cards are useless until Stage B produces episodes. Mitigation: Plan `2026-11-09-002` runs in parallel (design review).

## Documentation / Operational Notes

- `docs/architecture.md`: the local app, state machine, sandbox, parameterized examples, sweep and oracle.
- `AGENTS.md`: approval happens only in the app; the new `app/` and `intake/` packages; `redflag-sim app`.
- `docs/user_guide.md`: written for non-technical users.
- Run `/ce:compound` after Units 3, 6 and 7. These are the most likely sources of surprises.

## Sources & References

- **Origin document:** [docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md](../brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md) (R27–R37)
- Previous plan: [docs/plans/2026-09-30-001-feat-world-core-and-detector-prototype-plan.md](2026-09-30-001-feat-world-core-and-detector-prototype-plan.md)
- Design review: Fable Advisor session, 2026-11-09 (surface inversion, second detector cut, oracle derived from the card, sandbox first)
- Architecture: [docs/architecture.md](../architecture.md)

## Implementation status (2026-11-10)

All ten units are implemented on `feat/local-app-guided-approval`, and `/ce:review` findings are fixed (354 tests; ruff clean). The plan stays `active` until these are done:

- **Live runs (deferred by the user):**
  - regenerate both cards' parameterized positives and rerun Stage A with the sweep and checks;
  - the funnel detector is expected to fail over-citation and the `outflow_ratio` boundary until it cites only outflows. Whether c4 means all debits or only outflows of the deposited cash is a card-meaning question to confirm;
  - the FIN-2014-A005 intake run (`redflag-sim intake <pdf>`; the user will provide the PDF).
- **Manual checks:** the Unit 9 walk-through on both cards, started with `uv run redflag-sim app`.
- **Follow-ups found in review:**
  - a CLI for the app's non-approval actions (agent parity; approval stays human-only);
  - idempotent re-submission of a partly failed intake;
  - moving the worker-side runners out of `service.py`.
