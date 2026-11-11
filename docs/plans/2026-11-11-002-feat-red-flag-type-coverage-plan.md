---
title: "feat: Red flag type coverage — Jev routing, playbooks, normal behavior profiles (types 1A, 2A, 3A first)"
type: feat
status: active
date: 2026-11-11
origin: docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md
---

# Red flag type coverage: Jev routing, playbooks and normal behavior profiles

## Overview

This plan makes the system handle red flags by type, as in the user's taxonomy (types 1A–8). It starts with three types, each testing a different capability:

- **1A, amount-based:** works today. It proves the playbook framework doesn't regress anything.
- **2A, self-relative:** needs persona attributes and a normal behavior profile to deviate from.
- **3A, shared attributes:** needs addresses, phones and the like, and background realism around them.

Four things are built for them:

1. Routing through TypeSafe Jev, which stays internal.
2. Composable per-type playbooks: agent guidance, intake questions, timeframes and scenario displays.
3. A library of normal behavior profiles that the user signs off and can adjust.
4. The observable data those three types need.

Later types (1B/1C/1D, 2B/2C, 3B/3C, 4, 5, 6, 7) are phased afterwards, and listed here only at roadmap level.

## Problem frame

Red flags vary widely in the data needed to simulate them (see origin). Today:

- One prompt per role serves every type.
- Triage tags red flags by type (Plan 2026-11-09-001 deviation), but nothing uses the tags yet.
- Every customer gets one retail behavior unless a script hand-tunes it.
- The observable data has no addresses, phones or persona attributes beyond occupation.

So red flags about a customer's own profile (2A) or about shared contact details (3A) can't be expressed, approved or verified. Normal behavior also differs between institutions and segments, and the user needs to see it, adjust it and sign it off, because red flags are defined against it.

## Requirements trace

All requirement numbers are from the origin document.

- **R40:** cards record their taxonomy tags. Triage already produces them (Plan 2026-11-09-001); this plan stores them on the card and uses them.
- **R41:** type-driven timeframes, as phases (baseline weeks, anomaly weeks, …).
- **R42:** observable data as core tables plus extensions. Here: `parties` and `kyc_attributes`.
- **R43:** optional party detail columns. Deferred to the 1B phase, except what 3A needs.
- **R44:** isolation of every new column and table.
- **R45:** background populations realistic for shared attributes (3A) and drawn from profiles.
- **R50–R51:** routing is internal. Jev is the default backend, a frontier model is the fallback, and uncertain red flags get more playbooks rather than a type question.
- **R52:** composable playbooks.
- **R53:** type-specific intake questions (1A, 2A, 3A here).
- **R54:** type-specific scenario displays (1A, 2A, 3A here).
- **R55:** routing is audited and repeatable; playbook versions are recorded on cards.
- **R56:** isolation is unchanged.
- **R57:** a library of normal behavior profiles, chosen from customer type, segment and industry.
- **R58:** user sign-off and adjustment of profiles in the app.
- **R59:** defaults work before sign-off, and the report states profile status.
- **R60:** red flags act on the signed-off profile; profile-relative card parameters.
- **R61:** profile versioning and re-checks.

Success criteria carried forward and scoped to this plan:

- Routing on the hand-labelled set: primary tag correct at least 85% of the time, the tag set misses a needed type on fewer than 5% of red flags, and Jev and the frontier model are scored side by side.
- A user reviews, adjusts and signs off the profiles a run uses in about 15 minutes, without rule names or code.
- Episodes from one card under two different signed-off profiles both pass the detector, and their amounts follow each profile.
- One card each for 1A, 2A and 3A passes Stage A using only observable tables, and a non-technical tester approves each without meeting taxonomy terms.
- A leak scan over every observable table, including the new ones, finds no red flag names, roles or tags.

## Scope boundaries

- **Types beyond 1A, 2A and 3A** get roadmap entries only (see Phased delivery). That includes events (R46), watchlists (R47–R48), relationships, cash detail, the 1B party columns and the jurisdiction list.
- **Users never see types, tags, probabilities or the word "Jev"** (R50).
- **Only red flag statements and their source citations go to Jev.** Institution profile values and approval answers are never sent to TypeSafe.
- **No real-person data, and no live registry calls** (see origin).
- **Stage B is planned separately** (2026-11-11-001). This plan adds the hooks Stage B consumes (background provider and profile status) but doesn't change the Stage B pipeline.

## Context and research

### Relevant code and patterns

This plan builds on `feat/local-app-guided-approval`, which must be merged first.

- **Routing:**
  - `src/redflag_sim/intake/routing.py` has `TAGS`, `Routing`, `Tag`, the `TriageRouter` protocol, `ModelRouter`, `parse_routing` and `plain_reason` (it scrubs type words), plus the thresholds `EXCLUDE_CONFIDENCE`, `ASK_ABOVE` and `SECONDARY_MIN`.
  - Tags are stored on `intake_items.tags`, `cards.tags` (via `service.card_tags`) and the `drafted` audit record.
- **Prompts:**
  - `intake/prompts/card_author.md`
  - `stage_a/prompts/example_author.md`, `detector_author.md`, `world_api.md`
  - `stage_a/authors.py`: `example_author_message`, `detector_author_message`
  - `intake/author.py`: `author_message`
- **World:**
  - `world/rules.py`: the `Rule` protocol (month-scoped `propose(ctx)`), `Salary`, `Rent`, `CardSpend`, `OccasionalCash`, `AtmWithdrawal`, `CashDeposits`, `Payments`, `DEFAULT_RETAIL_RULES`, `DEFAULT_SMALL_BUSINESS_RULES`.
  - `world/core.py`: `Customer` has `type`, `segment` and `occupation_or_industry`; `apply_normal_model` defaults to the retail rules.
  - `world/export.py`: `COLUMNS`, `DUCKDB_TYPES`, the leak refusal.
  - `world/draws.py`: named draws and `fake()`.
- **Cards:**
  - `cards/schema.py`: `Param` with `comparison`, `unit`, `semantics`; `Condition.profile_refs` matches `profile.<…>` in rules; `UNITS`; `MEASURE_STATS`.
  - `cards/render.py` renders the meaning sentence.
  - `stage_a/oracle.py` and `world/measure.py` hold the measure stats.
- **Background:** `stage_a/tools.background_worlds` (5 seeds; retail occupations and 3 businesses) feeds `stage_a/checks.background_check`.
- **App:**
  - `app/keys.py` has `PROVIDERS` for Keychain entries; `app/store.py` has `SCHEMA` and `ADDED_COLUMNS`.
  - `app/service.py`, `app/state.py` (the card state machine; `needs_attention`), `app/jobs.py` (job kinds).
  - Pages: `app/ui/pages/meaning.py`, `behavior.py`, `approve.py`, `settings.py`.

### Institutional learnings

- **`local-app-state-ownership-and-worker-recovery-2026-11-10`:** one writer per piece of state. A profile change triggers re-checks that change card states, and only `app.state` may write card state.
- **`variant-sweep-oracle-span-and-semantics-2026-11-09`:**
  - New measure stats need the existential vs. universal question answered.
  - Relative parameters (R60) add a new stat family. Pin semantics explicitly.
- **`named-draw-world-and-near-miss-edge-cases-2026-10-03`:** month-scoped rules and calendar edges. Seasonality multipliers per month must keep named draws stable.
- **`deep-agents-openai-stage-a-gotchas-2026-10-03`:** offline `ScriptedModel` tests assert what each author receives. Playbook fragments must be checked the same way.

### External references

- **TypeSafe Jev** is a "System One" decision model. It takes unstructured state plus typed questions, and returns one typed answer per question with calibrated probabilities:
  - yes/no ("Noul")
  - one option from a list you define ("Choice")
  - a position on a scale you define ("Score")

  It never generates text.
- **Access:** available through TypeSafe's API, OpenRouter and Vercel AI Gateway, with model IDs like `jev-1.13` / `jev-1.14-20261014`; sources disagree on the exact ID.
- **Caveat:** the calibration claims are TypeSafe's own. Sources: [OpenRouter: What is Jev](https://openrouter.ai/blog/insights/what-is-jev/), [Flavio Copes: typed decisions with Jev](https://flaviocopes.com/jev/), [DataCamp: System One models](https://www.datacamp.com/blog/system-one-models-jev), [arXiv 2609.28940](https://arxiv.org/pdf/2609.28940).

## Key technical decisions

- **Jev routing is asked as typed questions.**
  - Ask one **Choice** question for the primary tag; its options are the 17 tags, each described in plain words from the taxonomy.
  - Ask one **Noul** question per tag, e.g. "Does simulating this red flag require activity compared with similar customers?"
  - Combine the answers into the existing `Routing` object: the primary comes from Choice; secondaries are the Noul answers with p ≥ `SECONDARY_MIN`. The `p(8)` thresholds stay unchanged.

  Rationale: the multi-label requirement (R51) maps naturally onto independent yes/no questions, and Jev's calibration claims apply per question.
- **Jev can't write the plain-language reason,** because it never generates text. The reason comes from a fixed sentence per tag set (e.g. 8: "This depends on facts that bank transaction and account data can't show"), or, when the router is unsure, from a short frontier-model call. That call only explains; it never decides.
- **Fallback chain:** `JevRouter` → `ModelRouter`, on a missing key, HTTP error or invalid answer. The audit record stores the backend that actually answered, its model ID and the probabilities.
- **Jev is reached directly through TypeSafe's API, with `JEV_API_KEY`.** The key is stored as a new Keychain provider in `app/keys.PROVIDERS`, and `.env` is used for development. The transport (direct API vs. OpenRouter) is confirmed at implementation (see Deferred).
- **Playbooks are package data plus a small composer, not agents.**
  - Each playbook lives in `src/redflag_sim/playbooks/<tag>/` and holds `playbook.yaml` and a few prompt fragments.
  - `playbook.yaml` holds the needed tables and fields, timeframe phases, question templates and the display kind.
  - The fragments are `card_author.md`, `example_author.md`, `detector_author.md` and `generator.md`.
  - `compose(tags) -> PlaybookSet` merges them: questions deduplicated by key, the longest timeframe phases, the primary's display first, and fragments concatenated per role.
  - The version is a content hash of the playbook directory.
- **Each role gets only its own fragments.** The detector author gets `detector_author.md` fragments and nothing from the example or generator side (R56). This is enforced in the composer API: one accessor per role, never "all fragments".
- **Profiles are data on top of the existing rules, not new rule classes.** A profile is YAML: the profile ID, plain-language name and sentence template, and the customer type (`individual` or `business`). It also holds:
  - **rule specs:** which existing `Rule` classes, with their distributions
  - **mix:** cash share
  - **seasonality:** 12 monthly multipliers
  - **size scale:** e.g. employees or revenue band, which scales amounts
  - **plain controls:** which knobs the user can turn, with their ranges

  `world/profiles.py` turns a profile into rule instances, so the world core stays the only generator.
- **`apply_normal_model` picks the profile from the customer.** It resolves through `segment` → `occupation_or_industry` → the nearest profile, using a synonym table; an unknown occupation is mapped once by a typed decision and cached in the store. A business never resolves to an individual profile, or the reverse; that raises `WorldInvariantError`. An explicit `rules=` still wins, so the Stage A examples keep working.
- **Seasonality multiplies counts and amounts per month, inside the rule context,** using the month's named draws. It must never change the draw names, so named draws stay stable.
- **Profile values live in the app store, versioned.**
  - The library ships the defaults.
  - The store holds the institution's signed-off versions: profile ID, version, params JSON, signed_off_by and at, and a sha.
  - World builds read the effective profile set; it is passed into sandboxed scripts as a JSON input file, never read from the store directly.
  - Cards, Stage A runs and episodes record the profile versions they used.
- **Always export `parties` and `kyc_attributes`, populated for every customer** (resolving the origin's optional-tables question for these two). Both are populated for all customers from their profiles, so the tables' presence says nothing about which red flags are in a run. Sparse tables added later (events, watchlist, relationships, cash detail) stay optional, and are decided in their phases.
- **Background realism for 3A.** The background provider draws households (2–4 people sharing an address), apartment buildings (shared street address, different units) and businesses at a shared commercial address. A planted 3A pattern must stand out (many unrelated people sharing a phone or address and making cash transactions to one beneficiary) without ordinary sharing triggering the detector. The background check enforces this.
- **Relative card parameters (R60) use a new `unit: ratio` with `relative_to: profile.<key>`.** The oracle and measure compute the realized ratio against the customer's own profile values: the expected monthly cash for a 2A customer, from that customer's profile. Card settings stay what the user approved; realized amounts follow the profile.

## Open questions

### Resolved during planning

- **One agent per type or composable playbooks?** Composable playbooks (see origin).
- **Optional vs. always-exported tables,** for `parties` and `kyc_attributes`: always exported and fully populated (see the key decisions).
- **How Jev gives multi-label probabilities:** a Choice question for the primary and a Noul question per tag (see the key decisions).
- **Where profile values come from in a sandboxed build:** a JSON input file copied into the run root, never read from the store.
- **Does 1A need anything new?** No new data. Its playbook formalizes today's behavior, and it's the regression baseline for the framework.

### Deferred to implementation

- **[Needs research] Jev API transport and schema.** Direct TypeSafe API or OpenRouter, the exact model ID, the request format for typed questions, and per-question confidence. Confirm against TypeSafe's own docs before writing `JevRouter`; third-party sources disagree on IDs. Write the HTTP client so the transport can be switched by config.
- **Thresholds.** Whether `SECONDARY_MIN` and `ASK_ABOVE` need different values for Jev than for the frontier model. Decide from the calibration evaluation in Unit 2.
- **The occupation synonym table's size,** and whether nearest-profile mapping needs the model often. Measure on the FinCEN advisories already used for intake.
- **Profile control set.** Which controls are actually understandable to users; refine after the first walk-through.
- **Jurisdiction risk list source and refresh** (origin's open question). Deferred to the 4A phase.

## High-level technical design

> *This illustrates the intended approach and is directional guidance for review, not implementation specification. The implementing agent should treat it as context, not code to reproduce.*

```mermaid
flowchart LR
    RF[Red flag statement] --> R{Router}
    R -->|Jev: Choice + Noul per tag| T[Routing: primary + secondary tags, p]
    R -.fallback.-> M[ModelRouter]
    M -.-> T
    T --> PB[compose tags → PlaybookSet]
    PB --> CA[Card author + card_author fragments]
    PB --> Q[Intake questions → card params / profile picks]
    PB --> EX[Example author + example fragments]
    PB --> DA[Detector author + detector fragments only]
    PB --> D[Scenario display kind]
    PB --> GB[Stage B generator + generator fragments]
    PF[(Signed-off profiles, versioned)] --> W[World core: apply_normal_model picks profile]
    W --> EX
    W --> BG[Background provider: households, buildings]
    BG --> CHK[Background silence check]
    PF -->|change| RC[Re-check job → needs_attention via app.state]
```

## Implementation units

### Phase 1: Routing and playbooks

- [ ] **Unit 1: Jev router with fallback**

**Goal:** Route red flags through Jev, falling back to the existing model router, behind the same `TriageRouter` protocol.

**Requirements:** R50, R51, R55

**Dependencies:** Plan 2026-11-09-001 merged

**Files:**
- Create: `src/redflag_sim/intake/jev.py`, with `JevRouter`, the question builder, the answer-to-`Routing` mapping, and a transport client that can be switched by config.
- Create: `src/redflag_sim/intake/prompts/tag_questions.yaml`, the plain-language Choice option and Noul question per tag, derived from `route.md`'s taxonomy text.
- Modify: `src/redflag_sim/intake/routing.py`: a `FallbackRouter(primary, fallback)`, and a reason helper for answers that come without text.
- Modify: `src/redflag_sim/app/keys.py`: add `JEV_API_KEY` to `PROVIDERS`.
- Modify: `src/redflag_sim/app/service.py`: choose the router (Jev if a key is set, else the model) and record the backend in the `drafted` audit.
- Modify: `src/redflag_sim/app/ui/pages/settings.py`: a "Decision service key" field, worded without "Jev" if possible; keys aren't type terms, but keep the wording neutral.
- Modify: `.env.example`: add `JEV_API_KEY=`.
- Test: `tests/intake/test_jev.py`, `tests/intake/test_routing_fallback.py`

**Approach:**
- Build the questions from `tag_questions.yaml`. Send only the statement and its citation.
- Map the answers into `Routing`, keeping the thresholds and the exclusion and question logic unchanged.
- Reasons:
  - When the route is confident, a fixed reason per primary tag, or the 8 reason.
  - When unsure (top p < 0.6 or `p(8)` ≥ `ASK_ABOVE`), a short frontier-model reason call.
- Every reason passes through `plain_reason`.
- Network errors, a missing key or malformed responses fall back to `ModelRouter`, with an audit note. No retries beyond one, so intake stays fast.

**Execution note:** Implement test-first against a recorded or fake transport. Live Jev calls are opt-in only.

**Patterns to follow:** `intake/routing.ModelRouter`, `parse_routing`, `plain_reason`; `app/keys.py`.

**Test scenarios:**
- A fake Jev response with Choice=2A (0.8) and Noul 2A=0.85, 5A=0.4, 8=0.05 gives primary 2A, secondary 5A, no question and no exclusion.
- Noul `p(8)` = 0.6 while the primary isn't 8 gives a user question with a plain reason.
- Choice=8 with p 0.9 is excluded with the fixed 8 reason.
- A missing key uses `ModelRouter`, and the audit says so.
- A timeout falls back once, and the audit records the fallback reason.
- Malformed responses (a missing question ID, a probability outside [0, 1]) fall back.
- The request payload contains only the statement and citation: no profile values, no card parameters, no answers.
- Reasons never contain tag codes, type words or "Jev" (reuse the `_TYPE_WORDS` scan).

**Verification:** Offline tests pass. An opt-in live call on 3 known statements returns sensible tags.

- [ ] **Unit 2: Routing evaluation harness and labelled set**

**Goal:** Measure Jev and the frontier model on the same labelled red flags, and keep it as a regression check.

**Requirements:** R50, the success criteria (85% primary, < 5% missed types), R21 comparison

**Dependencies:** Unit 1

**Files:**
- Create: `tests/fixtures/routing/labelled_flags.yaml`: about 50 statements from FinCEN/FFIEC material, each with primary and required tags and a source citation.
- Create: `src/redflag_sim/intake/evaluate.py`: primary accuracy, the missed-type rate, Brier score, a reliability table (bins of p vs. hit rate), and a per-tag confusion table.
- Modify: `src/redflag_sim/cli.py`: a developer command `redflag-sim eval-routing [--backend jev|model|both]`, opt-in and live.
- Test: `tests/intake/test_evaluate.py` (metrics on synthetic predictions)

**Approach:**
- The labelled set is drafted by a model from the advisories and confirmed by the user. The user is the developer here, and this is a one-off review of a YAML/CSV table, not an app flow.
- Results are written to `runtime/eval/routing-<date>.md`, and summarized in a `docs/solutions/` note after the first comparison.

**Test scenarios:**
- The metrics match hand-computed values on a 6-item synthetic set.
- The reliability bins handle empty bins.
- A missed required tag is counted once per statement.

**Verification:** The harness runs both backends on the labelled set. The thresholds in Unit 1 are confirmed or adjusted from the results, with the change recorded.

- [ ] **Unit 3: Playbook framework and the 1A playbook**

**Goal:** Composable playbooks wired into every agent role, with no behavior change for existing cards.

**Requirements:** R40, R41, R52, R55, R56

**Dependencies:** Unit 1 (tags), but it can start in parallel against the stored tags

**Files:**
- Create: `src/redflag_sim/playbooks/__init__.py`: `load(tag)`, `compose(tags)`, `PlaybookSet` with per-role fragment accessors, `version` (a content hash), timeframe merge and question merge.
- Create: `src/redflag_sim/playbooks/1A/playbook.yaml`, `card_author.md`, `example_author.md`, `detector_author.md`, `generator.md`. The content is today's implicit guidance for amount and threshold patterns.
- Modify:
  - `src/redflag_sim/cards/schema.py`: optional `tags` (primary and secondary), `playbooks` (tag → version) and `timeframe` (phases in weeks) on `Card`, and their round-tripping.
  - `src/redflag_sim/intake/author.py`: `author_message`.
  - `src/redflag_sim/stage_a/authors.py`: `example_author_message`, `detector_author_message`.

  Each appends that role's fragments for the card's tags.
- Modify: `src/redflag_sim/app/service.py`: write the tags and playbook versions onto the card at drafting, and run routing again when the user edits the meaning sentence (R55). If the tags change, flag the new playbook's questions as unanswered.
- Test: `tests/playbooks/test_compose.py`, `tests/stage_a/test_author_isolation.py` (extend the existing isolation tests)

**Approach:**
- The fragments are short and specific: what data the type needs, common mistakes, and realism notes.
- Timeframe defaults per tag come from the taxonomy table (e.g. 1A: total 2 weeks, range 1–4; 2A: baseline 12 and deviation 8).
- A card without tags (legacy prototype cards) composes an empty set and behaves exactly as today.

**Patterns to follow:** `stage_a/authors.py` message builders; the `_prompt()` loader.

**Test scenarios:**
- `compose(["1A"])` gives 1A's fragments, questions and timeframe.
- `compose(["2A", "5A"])` keeps the longest phases and deduplicates questions sharing a key.
- The primary tag's display is first.
- The detector author's message for tags [2A, 3A] contains the detector fragments and no example or generator fragment text (a marker-string test).
- Changing any file in a playbook directory changes its version hash.
- A legacy card without tags produces the same messages as before (a golden comparison).
- Editing the meaning sentence triggers re-routing. Changed tags add the new questions; unchanged tags change nothing.

**Verification:** All existing Stage A and intake tests pass unchanged. The isolation tests are extended to fragments.

### Phase 2: Normal behavior profiles

- [ ] **Unit 4: Profile library and profile-driven normal model**

**Goal:** Customers get everyday activity from a profile matched to who they are.

**Requirements:** R57, R60 (hook), R44

**Dependencies:** None in this plan; touches the world core only

**Files:**
- Create: `src/redflag_sim/world/profiles.py`:
  - the profile schema and loader
  - `resolve(customer) -> Profile` (segment, then industry or occupation, then nearest; never across types)
  - `rules_for(profile, params) -> tuple[Rule, ...]`
  - seasonality and size scaling
- Create: `src/redflag_sim/world/profiles/*.yaml`, the first library:
  - individuals: salaried, hourly or gig worker, self-employed, retiree, student, benefits recipient
  - businesses: cash-intensive (restaurant, convenience store, car wash), retail store, professional services, construction and trades, nonprofit, shell or holding company

  Import/export and money services businesses are deferred to the 3B/4A phases.
- Create: `src/redflag_sim/world/profiles/synonyms.yaml`, mapping occupations and industries to profiles.
- Modify: `src/redflag_sim/world/core.py`: `apply_normal_model` uses `resolve` when `rules` is None. It also accepts `profiles=` (the effective set) through `World` construction or an input file.
- Modify: `src/redflag_sim/world/rules.py`: a month multiplier hook in `RuleContext` for seasonality; draw names unchanged.
- Modify: `src/redflag_sim/stage_a/prompts/world_api.md`: document profile-driven defaults.
- Test: `tests/world/test_profiles.py`, `tests/world/test_seasonality.py`

**Approach:**
- `WorldInvariantError` if a business resolves to an individual profile, or the reverse, or nothing resolves without the model mapping.
- Unknown occupations are resolved outside the world core. The app layer runs the typed-decision mapping and passes the result in, so the world core stays deterministic and offline.

**Execution note:** Write the world invariants test-first (see AGENTS.md).

**Patterns to follow:** `world/rules.py` dataclass rules and the `DEFAULT_*` tuples; `world/draws.py` distributions.

**Test scenarios:**
- A business with industry "restaurant" resolves to the cash-intensive profile, and its month has card settlements plus frequent cash deposits.
- A nurse resolves to salaried.
- A business with no match raises; it never falls back to retail.
- Seasonality: December multiplier 1.5 gives a higher December total than July for the same seed. Every draw outside the affected rules is unchanged (a named-draw stability test).
- A size scale doubling scales amounts and not counts (or as the profile defines), deterministically.
- An explicit `rules=` overrides the profile: the existing examples stay byte-identical (regression on the committed example exports).
- The same seed gives identical output (a reproducibility test).

**Verification:** The world test suite plus the new profile tests pass. The committed Stage A examples rebuild identically.

- [ ] **Unit 5: Profile store, sign-off page and re-checks**

**Goal:** The user sees, adjusts and signs off normal behavior per profile in plain language. Changes are versioned and re-checked.

**Requirements:** R58, R59, R61, R19 (extends the institution profile)

**Dependencies:** Unit 4

**Files:**
- Modify: `src/redflag_sim/app/store.py`: a `profiles` table (id, version, params, signed_off, signed_off_by, signed_off_at, sha, created).
- Modify: `src/redflag_sim/app/service.py`:
  - `profiles_in_use()`: profiles used by approved cards' examples and background, and later by Stage B runs
  - `profile_view(id)`: the sentence, a sample month and chart data
  - `adjust_profile(session, id, control, value)` (draft only)
  - `sign_off_profile(session, id)`
  - `effective_profiles()`
- Modify: `src/redflag_sim/app/jobs.py`: a new kind `profile_recheck`, which runs `background_check` for every approved card on background worlds built from the new profile set.
- Modify: `src/redflag_sim/app/state.py`: an event `profile_changed_fires` → `needs_attention` from `approved`, with the plain reason stored.
- Modify: `src/redflag_sim/stage_a/tools.py`: `background_worlds` takes the effective profiles.
- Create: `src/redflag_sim/app/ui/pages/normal_behavior.py`, with:
  - a list of profiles in use, each with a status: "using the default" or "signed off on <date>"
  - a profile view: a sentence, a sample month table and a few charts (amounts by channel, a year of activity)
  - controls, a refresh button for the sample, and sign-off
- Test: `tests/app/test_profiles_service.py`, `tests/app/test_normal_behavior_page.py` (AppTest), `tests/app/test_profile_recheck.py`

**Approach:**
- Adjusting creates a draft version, and sign-off freezes it. A signed-off change starts a `profile_recheck` job automatically, with the estimate shown first (it's cheap: no model calls).
- A detector that now fires on background makes the card `needs_attention`, with the message from the origin: "Your new normal for restaurants looks like this red flag…".
- The sample month is built by the world core in-process from library code only; no model-written code runs here.
- Defaults are usable without sign-off (R59). The Stage B report hook reads `effective_profiles()` statuses.

**Patterns to follow:**
- `app/service.edit_param`, `approve` for session checks and audit
- `app/state.transition` as the only state writer
- `app/ui/pages/meaning.py` for plain controls
- `app/ui/pages/check.py` for job progress

**Test scenarios:**
- Adjusting without a session is refused.
- An adjustment creates draft version 2. Sign-off freezes it, and a further adjustment creates version 3.
- Sign-off submits exactly one `profile_recheck` job.
- In a planted case, a restaurant profile's cash raised to structuring-like levels makes the structuring card's background check fire. The card goes to `needs_attention` through `app.state`, with the plain message.
- In a harmless change, approved cards stay approved.
- The page never shows rule class names or YAML keys (AppTest text scan).
- A profile not in use isn't listed.
- The audit records who signed off which version, and when.

**Verification:** The AppTest and service tests pass. A manual walk-through takes about 15 minutes or less for 3 profiles.

- [ ] **Unit 6: Profile-relative card parameters**

**Goal:** Cards can say "3–5× the customer's usual monthly cash", and the oracle and sweep evaluate that against each customer's profile.

**Requirements:** R60

**Dependencies:** Units 4–5

**Files:**
- Modify: `src/redflag_sim/cards/schema.py`: `Param.relative_to` (a `profile.<key>` reference) with `unit: ratio`, plus validation.
- Modify: `src/redflag_sim/world/measure.py`: a ratio stat (realized amount over the profile's expected value for that customer and window).
- Modify: `src/redflag_sim/stage_a/oracle.py` and `sweep.py`: evaluate ratios, and sweep ratio values instead of absolute amounts.
- Modify: `src/redflag_sim/cards/render.py`: plain sentences such as "about 3 to 5 times their usual monthly cash".
- Modify: `src/redflag_sim/stage_a/examples.py`: realized settings include the ratio, and the profile set is passed to example builds.
- Test: `tests/stage_a/test_relative_params.py`, `tests/world/test_measure_ratio.py`

**Approach:**
- The profile's expected value comes from the same profile parameters used to generate history. It's computed deterministically, not measured from the noisy history, so the oracle is exact.
- Document the semantics as universal over the window's qualifying postings, per the sweep learning.

**Execution note:** Implement test-first, including a planted mistake: a detector that uses an absolute threshold instead of a ratio must be caught by the sweep under a second profile.

**Test scenarios:**
- Under two signed-off profiles (small café vs. large restaurant), the same card's positive realizes different absolute amounts, and both get the oracle verdict "fire".
- A detector hard-coded to "> $20,000" passes under one profile and fails the sweep under the other.
- The render produces a plain ratio sentence.
- An invalid `relative_to` reference is a card error.

**Verification:** This meets the success criterion that episodes from one card under two profiles both pass and follow each profile.

### Phase 3: Data and types 2A and 3A

- [ ] **Unit 7: `parties` and `kyc_attributes` tables, plus background households**

**Goal:** The observable data needed for 2A and 3A, populated for every customer, with realistic sharing in the background.

**Requirements:** R42, R44, R45

**Dependencies:** Unit 4

**Files:**
- Modify: `src/redflag_sim/world/core.py`:
  - a `Party` record: address line, city, state, postal code, phone, email
  - `kyc` attributes per customer: a fixed key vocabulary, with values and effective dates
  - `add_customer(..., party=None, kyc=None)`: the defaults are drawn from the profile and named draws
  - an explicit `share_party(customers, fields)` helper for interventions
- Modify: `src/redflag_sim/world/export.py`: `COLUMNS` and `DUCKDB_TYPES` for `parties` and `kyc_attributes`; the leak scan covers them; the fixed attribute vocabulary is validated at export.
- Modify: `src/redflag_sim/cards/schema.py`: `required_fields` validation sees the new tables. No change needed beyond importing `COLUMNS`; verify.
- Modify: `src/redflag_sim/stage_a/tools.py` / `stage_b/background.py` (whichever exists when this lands): household, apartment-building and shared-commercial-address sharing in the background.
- Modify: `src/redflag_sim/stage_a/prompts/world_api.md`: document parties, KYC and `share_party`.
- Test: `tests/world/test_parties.py`, `tests/world/test_export_contract.py` (extend), `tests/world/test_background_sharing.py`

**Approach:**
- The KYC vocabulary for this phase is `annual_income`, `employer_type`, `business_type`, `employee_count` and `expected_cash_share`. Values come from the profile.
- The phone and email formats are realistic but obviously synthetic (reserved ranges, example domains).
- IDs stay opaque; party rows key on `customer_id`.

**Execution note:** Write the invariants and the leak scan test-first.

**Test scenarios:**
- Every customer has exactly one party row and the KYC keys for its profile type.
- A business doesn't get `annual_income`, and an individual doesn't get `employee_count`.
- A KYC key outside the vocabulary is refused at export.
- An evidence tag placed in a party field is refused.
- Background: households share addresses (2–4 people), and no phone is shared by more than a household.
- The same seed gives identical parties.
- The column contract test is updated, and DuckDB loads the new tables with the right types.

**Verification:** The export contract and leak tests pass. The new tables appear in a fixture world's `observable/`.

- [ ] **Unit 8: 2A and 3A playbooks, questions and scenario displays**

**Goal:** Type-specific intake questions and approval displays for 1A, 2A and 3A.

**Requirements:** R53, R54, R41

**Dependencies:** Units 3, 5, 7

**Files:**
- Create: `src/redflag_sim/playbooks/2A/…` and `src/redflag_sim/playbooks/3A/…` (playbook.yaml plus fragments).
- Modify: `src/redflag_sim/playbooks/1A/playbook.yaml`: question templates and the display kind `table`.
- Create: `src/redflag_sim/app/ui/displays.py`, with three renderers:
  - `table`: today's transaction table
  - `before_after`: the customer's baseline vs. the window, as a monthly chart plus a short sentence
  - `shares`: a "who shares what" table, with people as rows and shared address, phone or email as columns, highlighted
- Modify: `src/redflag_sim/stage_a/scenarios.py`: scenarios carry the display kind and the data the renderer needs, computed from the observable tables only.
- Modify: `src/redflag_sim/app/ui/pages/meaning.py`, `behavior.py`, `approve.py`: render the playbook questions as plain inputs mapped to card parameters or profile picks, and use the display for each scenario. The primary display comes first.
- Test: `tests/playbooks/test_questions.py`, `tests/app/test_displays.py` (AppTest), `tests/stage_a/test_scenarios.py` (extend)

**Approach:**
- **Questions:**
  - **1A:** amount band, time window, channels.
  - **2A:** who the customer is (occupation or business type and size, picked from profiles), what's normal for them (a link to that profile's sign-off), and how big the change is (a ratio, Unit 6).
  - **3A:** what is shared (address, phone, email), and how many people.
- Questions are about behavior and never about thresholds (R20).
- Answers map to card parameters through the existing `edit_param` path, so versioning and audit stay as they are.

**Test scenarios:**
- A 2A card's meaning page asks the three 2A questions, and the answers change the card parameters and version.
- A card tagged [1A, 3A] shows the 1A and 3A questions without duplicates.
- A 3A scenario renders a shares table with the shared phone highlighted.
- A 2A scenario renders before/after, with the window marked.
- An AppTest text scan finds no tag codes, "type" plus digits, or "Jev" on any page.

**Verification:** AppTests pass, and a manual walk-through by a non-technical tester covers one card per type.

- [ ] **Unit 9: Prototype cards for 2A and 3A through Stage A**

**Goal:** Prove the full path on real red flags: intake, routing, playbooks, profiles, Stage A and approval.

**Requirements:** the success criteria for 1A, 2A and 3A; R40

**Dependencies:** Units 1–8

**Files:**
- Create: `cards/rf_activity_inconsistent_with_occupation/` (2A) and `cards/rf_shared_contact_currency/` (3A), via the app; committed after approval.
- Modify: `cards/rf_cash_structuring/card.yaml`: add tags [1A] and playbook versions (a re-approval through the app, since this is a card edit).
- Test: `tests/cards/test_prototype_cards.py` (static checks: required fields exist, tags present)

**Approach:** These are live runs, opt-in and approved by the user. Record the results and any surprises in the plan's results section, and in `docs/solutions/` via `/ce:compound`.

**Test scenarios:**
- Both new cards load, list only exported fields and carry tags and playbook versions.
- Stage A passes, including the background check against profile-driven households.

**Verification:** Both cards reach `approved` in the app. The 2A card also passes under two different signed-off profiles (Unit 6's criterion).

## Phased delivery

- **Phase 1 (Units 1–3):** routing and playbooks. Independent of Stage B; can run in parallel with Stage B Units 1–5.
- **Phase 2 (Units 4–6):** profiles. Touches the world core and the oracle. Land Unit 4 before Stage B Unit 6 (background provider), so Stage B can use profile-driven backgrounds directly.
- **Phase 3 (Units 7–9):** data and types 2A and 3A.
- **Later phases (separate plans), one per group:**
  1. **1B/1C/1D:** party detail columns on transactions (R43), `cash_detail`, instrument codes.
  2. **2B/2C:** peer populations in Stage B's background, assumed-persona KYC attributes.
  3. **3B/3C:** a `relationships` table, entity types, ownership display (flow diagram).
  4. **4A/4B:** the jurisdiction list (resolve its source and refresh), activity location columns.
  5. **5A/5B:** long histories and performance (R49), seasonality-aware detectors.
  6. **6:** the `events` table (R46) and a timeline display.
  7. **7:** the synthetic watchlist plus opt-in real-list matching (R47–R48).

## System-wide impact

- **Interaction graph:**
  - The world core now picks behavior by default, which touches every script that omits `rules=`. Stage A examples pass `rules=` explicitly, so they're unaffected; the regression test proves it.
  - The background check now depends on the effective profiles.
  - Card state can change from a profile change, via `app.state` only.
- **Error propagation:**
  - Jev failures degrade to the model router silently for the user, and are visible in the audit.
  - Profile resolution failures are world errors, and surface in example reports.
- **State lifecycle risks:**
  - Profile versions and card versions must both be recorded. A run or card referencing a deleted profile version must still be reproducible, so versions are immutable rows and are never deleted while referenced.
- **API surface parity:**
  - The developer CLI (`intake`, `stage-a`) must accept a profile set file, so it can reproduce app runs.
  - The Stage B generator consumes the same playbook fragments and profiles.
- **Integration coverage:**
  - profile change → re-check job → card state
  - routing → playbook → questions → card parameters

  Both cross several layers. Cover them with service-level tests using real SQLite and the fake models.

## Risks and dependencies

- **Jev access and API stability.** It's early access, and the sources disagree on model IDs. Mitigations: the fallback router, a transport switchable by config, and the evaluation harness as the gate before relying on its probabilities for exclusion.
- **Third-party data egress.** Only public red flag text is sent to Jev. The tests assert the payload contents.
- **Profile realism.** Default profiles are generic until users adjust them. The R59 report status makes this visible; the profile walk-through validates the controls.
- **World core changes ripple.** Profile defaults and the new tables affect Stage A, Stage B and the exports. Mitigations: the regression test on committed example exports, the export contract test, and landing Unit 4 before Stage B's background unit.
- **Plan ordering with Stage B.** Both touch `world/export.py` and the background provider. Coordinate by landing the type coverage Unit 4 and Unit 7 data model changes through small PRs, with the contract test as the guard.

## Documentation and operational notes

- `docs/architecture.md`:
  - the routing section (Jev, fallback, typed questions)
  - playbooks
  - profiles and sign-off
  - the observable contract (`parties`, `kyc_attributes`)
  - isolation rules for fragments
- `docs/user_guide.md`: "Normal behavior" (what the page is for and why sign-off matters), the new questions on the meaning page.
- `.env.example`: `JEV_API_KEY`.
- `/ce:compound` after the first routing evaluation, and after the first profile re-check that flags a card.

## Sources and references

- **Origin document:** [docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md](../brainstorms/2026-11-10-red-flag-type-coverage-requirements.md)
- **Taxonomy:** the user's research vault, `Red_flag_types.md`; summarized in the origin and in `intake/prompts/route.md`
- **Predecessor plan:** [docs/plans/2026-11-09-001-feat-guided-card-approval-local-app-plan.md](2026-11-09-001-feat-guided-card-approval-local-app-plan.md)
- **Companion plan:** [docs/plans/2026-11-11-001-feat-stage-b-episode-generator-plan.md](2026-11-11-001-feat-stage-b-episode-generator-plan.md)
- **External docs:** [OpenRouter: What is Jev](https://openrouter.ai/blog/insights/what-is-jev/), [Flavio Copes: typed decisions with Jev](https://flaviocopes.com/jev/), [DataCamp: System One models](https://www.datacamp.com/blog/system-one-models-jev), [arXiv 2609.28940](https://arxiv.org/pdf/2609.28940)
