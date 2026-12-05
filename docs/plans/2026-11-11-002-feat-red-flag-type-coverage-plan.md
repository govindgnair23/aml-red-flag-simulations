---
title: "feat: Red flag type coverage — routing evaluation, playbooks, normal behavior profiles (types 1A and 2A first)"
type: feat
status: active
date: 2026-11-11
revised: 2026-11-12
origin: docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md
---

# Red flag type coverage: routing, playbooks and normal behavior profiles

## Overview

This plan makes the system handle red flags by type, as in the user's taxonomy (types 1A–8). It starts with two types:

- **1A, amount-based:** works today. It proves the playbook framework changes nothing for it.
- **2A, self-relative:** needs persona attributes, and a normal behavior baseline to deviate from.

Four things are built:

1. A routing evaluation, with TypeSafe Jev as a candidate backend. It becomes the default only if it wins.
2. Composable per-type playbooks: agent guidance, intake questions, timeframes and scenario displays.
3. A library of normal behavior profiles that the user signs off and can adjust.
4. The observable data 2A needs.
5. A foundation for red flags that aren't purely about transactions (Phase 4): evidence on any observable row, fact interventions, detector citations beyond transactions, and Stage A examples built inside a small population.

3A (shared attributes) moves to the first later phase, once Stage B's combined dataset exists. The remaining types are phased after that.

*Revised 2026-11-12 after the Fable Advisor's design review; see "Review changes" at the end.*

## Problem frame

Red flags vary widely in the data needed to simulate them (see origin). Today:

- One prompt per role serves every type.
- Triage tags red flags by type, but nothing uses the tags.
- Every customer gets one retail behavior unless a script hand-tunes it.
- The data holds no persona attributes beyond occupation and expected volume.

Normal behavior also differs between institutions and segments, and the user needs to see it, adjust it and sign it off, because red flags are defined against it.

## Requirements trace

All requirement numbers are from the origin document.

- **R40:** cards record their taxonomy tags.
- **R41:** type-driven timeframes, as phases.
- **R42:** the extension tables. Here, `kyc_attributes`; `parties` comes with 3A.
- **R44:** isolation of every new table.
- **R45:** profile-driven background, plugged into Stage B's provider protocol.
- **R50–R51:** internal routing; when unsure, add playbooks rather than ask. Jev is gated on evaluation (see the key decisions).
- **R52:** composable playbooks.
- **R53–R54:** type-specific questions and displays (1A and 2A here).
- **R55:** routing audit; playbook versions on cards.
- **R56:** isolation is unchanged.
- **R57–R61:** the profile library, user sign-off, defaults before sign-off, profile-relative parameters, versioning and re-checks.

Success criteria carried forward and scoped to this plan:

- **Routing on the labelled set:** primary tag correct at least 85% of the time; the tag set misses a needed type on fewer than 5% of red flags; the frontier model and Jev are scored side by side.
- **Profiles:** a user reviews, adjusts and signs off the profiles a run uses in about 15 minutes, without rule names or code.
- **Relative parameters:** episodes from one 2A card under two different signed-off profiles both pass the detector, and their amounts follow each profile.
- **Prototype cards:** one card each for 1A and 2A passes Stage A using observable tables only, and a non-technical tester approves each without meeting taxonomy terms.
- **Leak scan:** a scan of every observable table finds no red flag names, roles or tags.

## Scope boundaries

- **3A and every later type** get roadmap entries only (see Phased delivery). That includes `parties`, household sharing, events, watchlists, relationships, cash detail, the 1B party columns and the jurisdiction list.
- **Users never see** types, tags, probabilities or the word "Jev".
- **Only red flag statements and their citations ever go to Jev.** Profile values and answers never do.
- **No real-person data, and no live registry calls.**
- **Stage B is a separate plan** (2026-11-11-001). It owns the background provider protocol; this plan plugs a profile-driven provider into it.
- **Cut from v1, after review:**
  - Jev as the default without evaluation.
  - 3A.
  - Seasonality and size-scale multipliers in the first profile library.
  - The occupation synonym table and model mapping.

## Context and research

### Relevant code and patterns

Plan 2026-11-09-001 is merged on master (`795e5e2`).

- **Routing:** `intake/routing.py` defines:
  - `TAGS`, `Routing`, `Tag`, the `TriageRouter` protocol and `ModelRouter`
  - `parse_routing` and `plain_reason`, with the `_TYPE_WORDS` scrub
  - the thresholds `EXCLUDE_CONFIDENCE`, `ASK_ABOVE` and `SECONDARY_MIN`

  Tags are stored on `intake_items.tags`, `cards.tags` and the `drafted` audit.
- **Prompts and message builders:**
  - `intake/prompts/card_author.md`, `route.md`
  - `stage_a/prompts/example_author.md`, `detector_author.md`, `world_api.md`
  - `stage_a/authors.example_author_message`, `detector_author_message`
  - `intake/author.author_message`
- **World:**
  - `world/rules.py`: the month-scoped `Rule.propose(ctx)` and the built-in rules, plus `DEFAULT_RETAIL_RULES` and `DEFAULT_SMALL_BUSINESS_RULES`
  - `world/core.py`: `Customer.type`, `segment`, `occupation_or_industry`; `apply_normal_model` defaults to the retail rules
  - `world/export.py`: `COLUMNS`, `DUCKDB_TYPES`, the leak refusal
  - `world/measure.py`: `measure`, `measure_rows`
- **Cards and oracle:**
  - `cards/schema.py`: `Param` with `comparison`, `unit`, `semantics`; `Condition.profile_refs`; `UNITS`; `MEASURE_STATS`
  - `cards/render.py`
  - `stage_a/oracle.expected_verdict`, `stage_a/sweep.py`
- **App:**
  - `app/keys.PROVIDERS`, `app/store.py`
  - `app/service.list_approved_cards` (the run guard)
  - `app/state.py`, the only card-state writer
  - `app/jobs.py`
  - pages: `meaning.py`, `behavior.py`, `approve.py`, `settings.py`

### Institutional learnings

- **`local-app-state-ownership-and-worker-recovery-2026-11-10`:** profile re-checks change card state only through `app.state`.
- **`variant-sweep-oracle-span-and-semantics-2026-11-09`:** each new stat needs its existential or universal reading pinned. Relative parameters add a baseline stat.
- **`named-draw-world-and-near-miss-edge-cases-2026-10-03`:** keep draw names stable. Any future multiplier is applied after the draw (see the key decisions).
- **`deep-agents-openai-stage-a-gotchas-2026-10-03`:** offline `ScriptedModel` isolation tests, extended to playbook fragments.

### External references

- **TypeSafe Jev** is a "System One" decision model. It takes unstructured state plus typed questions and returns one typed answer per question with calibrated probabilities:
  - yes/no ("Noul")
  - one option from a list ("Choice")
  - a position on a scale ("Score")

  It never generates text.
- **Access:** TypeSafe's API, OpenRouter or Vercel AI Gateway. Sources disagree on the model ID (`jev-1.13` vs. `jev-1.14-20261014`), and the calibration claims are the vendor's own.
- **Sources:** [OpenRouter: What is Jev](https://openrouter.ai/blog/insights/what-is-jev/), [Flavio Copes: typed decisions with Jev](https://flaviocopes.com/jev/), [DataCamp: System One models](https://www.datacamp.com/blog/system-one-models-jev), [arXiv 2609.28940](https://arxiv.org/pdf/2609.28940).

## Key technical decisions

- **Evaluate routing before choosing a backend.**
  - The labelled set and harness come first, run against today's `ModelRouter`.
  - Jev is added as an opt-in backend.
  - Jev becomes the default only if it meets the success criteria *and* calibrates better on the same set, as the earlier requirements (R21) say.
  - Without a Jev key, everything works on the frontier model, so a non-technical user never needs a second key.
- **Jev is asked as typed questions:** one Choice question for the primary tag, and one Noul question per tag. The answers map onto the existing `Routing` object and thresholds.
- **Jev doesn't write reasons, because it never generates text.**
  - For confident routes, the reason is a fixed sentence per tag.
  - For uncertain ones, a short frontier-model call writes it. That call explains; it never decides.
- **Fallback chain:** `JevRouter` → `ModelRouter`, on a missing key, an error or a malformed answer. The audit records the backend that answered, its model ID and the probabilities.
- **Playbooks are package data plus a composer.**
  - Each lives in `src/redflag_sim/playbooks/<tag>/` with `playbook.yaml` plus role fragments.
  - `playbook.yaml` holds the needed tables and fields, timeframe phases, question templates and the display kind.
  - The role fragments are `card_author.md`, `example_author.md`, `detector_author.md` and `generator.md`.
  - `compose(tags)` merges questions (deduplicated by key), keeps the longest phases and puts the primary display first.
  - The version is a content hash.
- **Each role gets only its own fragments.** One accessor per role, never "all fragments".
- **Customers name their profile explicitly.**
  - `add_customer(..., profile=<id>)` takes an ID from a closed list. The world API guide and the generator prompt list the valid IDs.
  - `apply_normal_model` uses the customer's profile when it has one, and an explicit `rules=` still wins.
  - Customers without a profile keep today's behavior exactly: the retail default for individuals, so saved scripts are unchanged.
  - A business customer with neither a profile nor `rules=` raises `WorldInvariantError`. Today it silently gets the retail default, which is the bug R57 forbids. The existing example scripts and background generators pass rules explicitly; a test proves it.
  - There is no synonym table or model mapping in v1.
- **Profiles are data on top of the existing rules.** A profile is YAML with:
  - its ID and plain name, a sentence template, and the customer type
  - its rule specs: existing `Rule` classes with distributions
  - its plain controls: which knobs the user may turn, with their ranges

  `world/profiles.py` turns a profile into rule instances.
- **No seasonality or size multipliers in v1.** "Small café" vs. "large restaurant" are separate profiles, or a plain amount control. When multipliers are added later, they are applied to the drawn value after the draw. For counts, a stable per-index keep decision means a changed multiplier doesn't move which days are chosen.
- **Profile values live in the app store, versioned.**
  - The library ships the defaults.
  - The store holds the institution's draft and signed-off versions.
  - Builds receive the effective profile set as a JSON input file in the run root, never by reading the store.
  - The profile-set hash and the package version join the reproducibility record, in Stage B's `manifest.json` and on cards.
- **Profile changes invalidate everything that depends on them.**
  - Each card stores the profile-set hash it was last checked against.
  - On a signed-off change, a `profile_recheck` job reruns the background check for every approved card. For cards with relative parameters, it also reruns the examples and the sweep.
  - `list_approved_cards` (the run guard) refuses a card whose checked hash doesn't match the effective set, and refuses all runs while a re-check is pending.
  - A card that fails moves to `needs_attention` through `app.state`, with a plain message.
- **Relative parameters reference only what the detector can see.** `relative_to` may name:
  - an exported value: a `kyc_attributes` key or `customers.expected_monthly_volume`, or
  - a named statistic over observable history, e.g. `baseline.monthly_cash_mean`: the mean monthly cash over the card's baseline phase before the window

  The oracle computes the same statistic from the exported non-evidence rows. `measure_rows` gains a baseline row set.

  Scripts size interventions with a deterministic `world.baseline(customer, stat, phase)` helper, so the planted amount is ratio × observable baseline. This keeps the card simulatable under R17 (every needed field is exported), and stops the oracle and detector disagreeing near thresholds.
- **`kyc_attributes` is always exported and populated for every customer from its profile.** Its presence says nothing about which red flags are present. The v1 vocabulary is fixed and neutral: `annual_income`, `employer_type`, `business_type`, `employee_count` and `expected_cash_share`. `parties` comes with 3A.

## Open questions

### Resolved during planning

- **Composable playbooks or one agent per type?** Composable playbooks (see origin).
- **How Jev gives multi-label probabilities.** A Choice question for the primary plus a Noul per tag.
- **Optional or always-exported `kyc_attributes`.** Always exported, fully populated.
- **Where profile values come from in a sandboxed build.** A JSON input file.
- **The baseline for relative parameters.** Observable only, as an exported value or a named stat over exported history (see the key decisions).

### Deferred to implementation

- **[Needs research] Jev transport and schema.** Direct API or OpenRouter, the model ID, the request format and per-question confidence. Confirm against TypeSafe's own docs, and make the transport configurable.
- **Thresholds.** Whether Jev needs different `SECONDARY_MIN` and `ASK_ABOVE` values. Decide from the evaluation.
- **The first library's control set.** Refine after the first walk-through.
- **Baseline stat names and phase alignment** with the card's timeframe phases (R41). Pin these when writing the first 2A card.

## High-level technical design

> *This illustrates the intended approach and is directional guidance for review, not implementation specification. The implementing agent should treat it as context, not code to reproduce.*

```mermaid
flowchart LR
    RF[Red flag statement] --> R{Router: Model default; Jev if it wins evaluation}
    R --> T[Routing: primary + secondary tags, p]
    T --> PB[compose tags → PlaybookSet]
    PB --> CA[Card author fragments]
    PB --> Q[Intake questions → card params / profile picks]
    PB --> EX[Example author fragments]
    PB --> DA[Detector author fragments only]
    PB --> D[Scenario display]
    PB --> GB[Stage B generator fragments]
    PF[(Signed-off profiles, versioned)] -->|JSON input file| W[World core: add_customer profile=id]
    W --> BL[world.baseline: observable stat]
    BL --> EX
    PF -->|change| RC[profile_recheck: background + examples/sweep for relative cards]
    RC --> ST[app.state → needs_attention]
    RC --> H[card.checked_profile_hash]
    H --> G[list_approved_cards guard]
```

## Implementation units

### Phase 1: Routing and playbooks

- [x] **Unit 1: Routing evaluation harness and labelled set**

**Goal:** Measure routing quality on a labelled set, starting with today's `ModelRouter`.

**Requirements:** R50, the routing success criteria, R21

**Dependencies:** none

**Files:**
- Create: `tests/fixtures/routing/labelled_flags.yaml`: about 50 statements from FinCEN and FFIEC material, each with primary and required tags and a citation. A model drafts it and the user confirms it, as a one-off review of a table.
- Create: `src/redflag_sim/intake/evaluate.py`: primary accuracy, the missed-type rate, Brier score, a reliability table and a per-tag confusion table.
- Modify: `src/redflag_sim/cli.py`: `redflag-sim eval-routing [--backend model|jev|both]` (opt-in, live)
- Test: `tests/intake/test_evaluate.py`

**Approach:**
- Results are written to `runtime/eval/routing-<date>.md`.
- The first `ModelRouter` result becomes the regression baseline.

**Test scenarios:**
- The metrics match hand-computed values on a 6-item synthetic set.
- Empty reliability bins are handled.
- A missed tag is counted once per statement.

**Verification:** The `ModelRouter` baseline is recorded. If it misses the 85% or 5% targets, the routing prompt is fixed before anything else in Phase 1.

**Results (2026-11-12):**
- Landed: `intake/evaluate.py` (metrics, report), `redflag-sim eval-routing --router model|jev|both` (opt-in, live), and a model-drafted labelled set of 55 statements, confirmed by the user. `--router` is used instead of `--backend`, which already names the author harness (`deepagents|codex`).
- Labels carry `acceptable` tags besides `required`: plausible extras that count as neither a miss nor a false positive, and are left out of the Brier score.
- Routing runs on its own model, `REDFLAG_SIM_ROUTER_MODEL` (default `openai:gpt-6-luna`, at the user's request), not the authoring model.
- **Baseline, `ModelRouter` on gpt-6-luna:** primary 85.5%, missed-type rate 9.1% (5 of 55), Brier 0.0188, 0 errors. It missed the 5% target: the router left out a secondary persona (2C: f23, f37), ownership (3C: f33), foreign-country (4A: f38) or first-ever-activity (5B: f45) type.
- **Prompt fix:** `route.md` now lists when to include 2C, 3C, 4A and 5B as secondaries. **After the fix:** primary 92.7%, missed 1.8% (1 of 55: f06, 4B), Brier 0.0194. Both targets met; this is the regression baseline. The fix was written against misses on this set, so it may overfit; watch the next labelled additions.

- [x] **Unit 2: Jev router (opt-in) with fallback**

**Goal:** Jev as an alternative `TriageRouter`, evaluated on the same set; the default only if it wins.

**Requirements:** R50, R51, R55

**Dependencies:** Unit 1

**Files:**
- Create: `src/redflag_sim/intake/jev.py`: `JevRouter`, the question builder, the answer-to-`Routing` mapping and a configurable transport.
- Create: `src/redflag_sim/intake/prompts/tag_questions.yaml`: plain-language Choice options and Noul questions per tag, derived from `route.md`.
- Modify: `src/redflag_sim/intake/routing.py`: `FallbackRouter(primary, fallback)`, and fixed reasons per tag.
- Modify: `src/redflag_sim/app/keys.py`: add `JEV_API_KEY` to `PROVIDERS`.
- Modify: `src/redflag_sim/app/service.py`:
  - choose the router from the setting `routing_backend`: the default is `model`, and it becomes `jev` only after a recorded evaluation win
  - audit which backend answered
- Modify: `.env.example`: add `JEV_API_KEY=`.
- Test: `tests/intake/test_jev.py`, `tests/intake/test_routing_fallback.py`

**Approach:**
- The payload is only the statement and its citation.
- The `Routing` thresholds and the exclusion and question logic are unchanged.
- Uncertain routes (top p < 0.6, or `p(8)` ≥ `ASK_ABOVE`) get a model-written reason, passed through `plain_reason`.

**Execution note:** Implement test-first, with a fake transport. Live calls are opt-in only.

**Patterns to follow:** `intake/routing.ModelRouter`, `parse_routing`, `plain_reason`; `app/keys.py`.

**Test scenarios:**
- Choice=2A (0.8) with Noul 2A=0.85, 5A=0.4 and 8=0.05: primary 2A, secondary 5A, no question.
- Noul `p(8)` = 0.6 with a non-8 primary: a user question with a plain reason.
- Choice=8 at 0.9: excluded, with the fixed reason.
- A missing key, a timeout or a malformed response falls back to `ModelRouter`, and the audit says why.
- The payload contains only the statement and citation.
- Reasons never contain tag codes, type words or "Jev".

**Verification:** `eval-routing --backend both` gives a side-by-side report. The decision to switch the default is recorded in the plan's results, with its numbers.

**Results (2026-11-12):**
- API shape confirmed against TypeSafe's own docs (docs.typesafe.ai/models and /api): `POST https://api.typesafe.ai/v1/systemone`, bearer key, `{model, state, questions}`; `choice` answers carry `probabilities`, `noul` answers a probability. Model IDs are `jev-1.14.0` (newest) and `jev-1.13.0`; `jev-latest` points to 1.14.0. We pin `jev-1.14.0` (`REDFLAG_SIM_JEV_MODEL`); the URL is configurable (`REDFLAG_SIM_JEV_URL`).
- Side by side, same set and day, `--router both`:

  | Backend | Primary | Missed-type rate | Brier | Errors |
  |---|---|---|---|---|
  | ModelRouter (gpt-6-luna, fixed prompt) | 92.7% | 1.8% | 0.0194 | 0 |
  | Jev `jev-1.14.0` | 87.3% | 0.0% | 0.0629 | 0 |

- **Decision: the default stays `model`.** Jev meets both targets but calibrates worse. Its 0% missed rate comes from emitting many tags at middle probabilities (232 false-positive tags, against 30 for the model). Its 0.5–0.8 bins are right 14–18% of the time, and its Brier score is about 3× the model's. It also routed two not-observable statements to observable types (f53 to 2A, f55 to 6). R21 requires better calibration, so Jev stays opt-in (`routing_backend = jev`).
- **Thresholds (deferred question):** Jev would need a much higher `SECONDARY_MIN` (about 0.8, from its reliability table) to stop adding spurious playbooks. That isn't changed, because Jev isn't the default; revisit if a later Jev version is evaluated.

- [x] **Unit 3: Playbook framework and the 1A playbook**

**Goal:** Composable playbooks wired into every agent role, with no change for existing cards.

**Requirements:** R40, R41, R52, R55, R56

**Dependencies:** none; uses the stored tags

**Files:**
- Create: `src/redflag_sim/playbooks/__init__.py`: `load`, `compose`, `PlaybookSet` with per-role accessors, `version`, and the timeframe and question merge.
- Create: `src/redflag_sim/playbooks/1A/` (`playbook.yaml` plus 4 fragments).
- Modify:
  - `src/redflag_sim/cards/schema.py`: optional `tags`, `playbooks` (tag → version) and `timeframe` (phases in weeks).
  - `src/redflag_sim/intake/author.py`: `author_message`.
  - `src/redflag_sim/stage_a/authors.py`: `example_author_message`, `detector_author_message`.

  Each message builder appends that role's fragments.
- Modify: `src/redflag_sim/app/service.py`:
  - write tags and playbook versions at drafting
  - run routing again when the meaning sentence is edited (R55); new tags flag the new questions as unanswered
- Test: `tests/playbooks/test_compose.py`; extend `tests/stage_a/test_author_isolation.py`

**Patterns to follow:** the `stage_a/authors.py` message builders and `_prompt()`.

**Test scenarios:**
- `compose(["1A"])` gives the 1A fragments, questions and timeframe.
- `compose(["2A", "5A"])` keeps the longest phases and deduplicates questions.
- The detector author's message for [1A, 2A] contains only detector fragments (a marker-string test).
- Any file change in a playbook directory changes its hash.
- A legacy card without tags produces the same messages as before (a golden comparison).
- Re-routing on a meaning edit adds only the new tags' questions.

**Verification:** The existing Stage A and intake suites pass unchanged, and the isolation tests cover the fragments.

**Results (2026-11-12):**
- `playbooks/` with `1A` (fields, a 4-week window, `display: table`, four role fragments; its questions arrive in Unit 8). Card schema: optional `tags`, `playbooks`, `timeframe`, written only when set (additive).
- Drafting stamps tags, playbook versions and timeframe on the card (in `intake.author.author_card`, so the CLI and app both get it; the override path `intake_one` stamps the stored routing too).
- The app has no meaning-sentence editor yet, so re-routing is a service operation and job (`service.reroute`, kind `reroute`), ready for the meaning page to call (Unit 8). It runs as a job because the router needs model keys, which only the worker has.
- Tests: `tests/playbooks/test_compose.py` holds the isolation marker tests, the legacy golden messages (`tests/fixtures/playbooks/legacy_messages.json`, captured before the builders changed) and the hash and merge tests. The re-route test is in `tests/app/test_service.py`. The plan's `tests/stage_a/test_author_isolation.py` does not exist; the isolation tests live with the playbook tests instead.

### Phase 2: Normal behavior profiles

- [ ] **Unit 4: Profile library with explicit profile selection**

> **Superseded (2026-12-05)** by `docs/plans/2026-12-02-001-feat-customer-segments-plan.md` (customer segments, R83–R97). Do not implement this unit; the segments plan replaces it.

**Goal:** Customers get everyday activity from a named profile, with no change for scripts that don't use one.

**Requirements:** R57, R44

**Dependencies:** none (world core only)

**Files:**
- Create: `src/redflag_sim/world/profiles.py`: schema, loader and `rules_for(profile, params)`.
- Create: `src/redflag_sim/world/profiles/*.yaml`, the first library:
  - individuals: salaried, hourly or gig, self-employed, retiree, student, benefits recipient
  - businesses: cash-intensive small (café), cash-intensive large (restaurant), retail store, professional services, construction and trades, nonprofit, shell or holding company
- Modify: `src/redflag_sim/world/core.py`:
  - `add_customer(..., profile=None)`, validated against the library and the customer type
  - `World(..., profiles=None)` for the effective set
  - `apply_normal_model` selection as in the key decisions
- Modify: `src/redflag_sim/stage_a/prompts/world_api.md`: the closed list of profile IDs with their plain descriptions.
- Test: `tests/world/test_profiles.py`

**Execution note:** Write the invariants test-first.

**Patterns to follow:** the `world/rules.py` dataclass rules and the `DEFAULT_*` tuples.

**Test scenarios:**
- A restaurant profile's month has card settlements plus frequent cash deposits.
- An unknown profile ID raises.
- A business customer given an individual profile raises.
- A business with neither a profile nor rules raises.
- An individual with neither keeps the retail default: the committed Stage A example exports and the background worlds rebuild byte-identically.
- An explicit `rules=` overrides the profile.
- Same seed gives identical output.

**Verification:** The world suite and the committed example regression pass.

- [ ] **Unit 5: Profile store, sign-off page, re-checks and run guard**

> **Superseded (2026-12-05)** by `docs/plans/2026-12-02-001-feat-customer-segments-plan.md` (customer segments, R83–R97). Do not implement this unit; the segments plan replaces it.

**Goal:** The user sees, adjusts and signs off profiles in plain language. Changes are versioned, re-checked and enforced at run time.

**Requirements:** R58, R59, R61, R19

**Dependencies:** Unit 4; Stage B's `background.py` protocol (Stage B Unit 5), for the profile-driven provider

**Files:**
- Modify: `src/redflag_sim/app/store.py`:
  - a `profiles` table (id, version, params, state draft|signed_off, signed_off_by, signed_off_at, sha)
  - a `cards.checked_profile_hash` column via `ADDED_COLUMNS`
- Modify: `src/redflag_sim/app/service.py`:
  - `profiles_in_use`, `profile_view`, `adjust_profile`, `sign_off_profile`, `effective_profiles`, `effective_profile_hash`
  - `list_approved_cards` also checks `checked_profile_hash` and refuses while a re-check is pending
- Modify: `src/redflag_sim/app/jobs.py`: kind `profile_recheck`.
- Modify: `src/redflag_sim/app/state.py`: event `profile_recheck_failed` → `needs_attention`.
- Create: `src/redflag_sim/stage_b/background_profiles.py`: a profile-driven `BackgroundProvider`, plugged into Stage B's protocol. Until Stage B Unit 5 lands, put it next to `stage_a/tools.background_worlds`, then move it.
- Create: `src/redflag_sim/app/ui/pages/normal_behavior.py`
- Test: `tests/app/test_profiles_service.py`, `tests/app/test_profile_recheck.py`, `tests/app/test_normal_behavior_page.py` (AppTest)

**Approach:**
- **The page:**
  - lists the profiles in use, each marked "using the default" or "signed off on <date>"
  - shows the profile sentence, a sample month (built in-process from library code only, so no model-written code runs) and two charts: amounts by channel, and activity over 12 months
  - has plain controls, refresh and sign-off
- **Sign-off** freezes the version and starts `profile_recheck` automatically (no model calls).
- **The re-check:**
  - reruns the background check for all approved cards
  - for cards with relative parameters, also reruns the examples and the sweep
  - writes `checked_profile_hash` on success, or moves the card to `needs_attention` with the plain message, e.g. "Your new normal for restaurants looks like this red flag…"

**Patterns to follow:** `app/service.edit_param`, `approve`; `app/state.transition`; the `meaning.py` controls; `check.py` job progress.

**Test scenarios:**
- Adjusting without a session is refused.
- A draft followed by sign-off freezes; a later edit creates a new version.
- Sign-off submits one re-check job.
- A planted case: raising restaurant cash to structuring-like levels makes the structuring card `needs_attention`.
- A harmless change keeps cards approved and updates their hash.
- The run guard refuses while a re-check is pending, and refuses a card with a stale hash.
- A relative-parameter card's re-check reruns its examples and sweep (call recorded).
- The page shows no rule class names or YAML keys.
- The audit records sign-offs.

**Verification:** The service, job and AppTest suites pass. A walk-through of 3 profiles takes about 15 minutes or less.

- [ ] **Unit 6: Observable baselines and relative parameters**

**Goal:** Cards can say "3–5× the customer's usual monthly cash", against a baseline the detector can see.

**Requirements:** R60, R17 (simulatable only with exported fields)

**Dependencies:** Units 4–5; Unit 7 (`kyc_attributes`) for attribute-relative parameters

**Files:**
- Modify: `src/redflag_sim/cards/schema.py`: `Param.relative_to`, which must be an exported column, a `kyc_attributes` key or a named baseline stat; `unit: ratio`; validation.
- Modify: `src/redflag_sim/world/measure.py`:
  - `measure_rows` accepts a baseline row set
  - baseline stats: monthly sum, mean and count by code over a phase
- Modify: `src/redflag_sim/world/core.py`: `World.baseline(customer, stat, phase)`. It is deterministic, and computed from the customer's generated non-evidence postings, exactly as the oracle will compute it from the exported rows.
- Modify: `src/redflag_sim/stage_a/oracle.py`, `sweep.py`: evaluate ratios against the observable baseline, and sweep ratio values.
- Modify: `src/redflag_sim/cards/render.py`: plain ratio sentences.
- Modify: `src/redflag_sim/stage_a/prompts/world_api.md`: document `world.baseline`.
- Test: `tests/stage_a/test_relative_params.py`, `tests/world/test_baseline.py`

**Approach:** The baseline phase comes from the card's timeframe phases (R41). Pin the semantics as universal over the phase's non-evidence rows of the named code.

**Execution note:** Implement test-first, including planted mistakes:
- a detector with an absolute threshold must fail the sweep under a second profile
- an intervention sized from hidden profile parameters (not `world.baseline`) must produce an oracle mismatch the tests catch

**Test scenarios:**
- `world.baseline` equals the oracle's baseline computed from the exported CSVs, exactly, on a fixture.
- Under café and restaurant profiles, the same 2A card's positive realizes different amounts, and the oracle says fire for both.
- A `relative_to` naming a non-exported field is a card error.
- The ratio renders as a plain sentence.

**Verification:** This meets the two-profile success criterion. The oracle and a correct detector agree at ratio boundaries.

### Phase 3: Type 2A

- [ ] **Unit 7: `kyc_attributes` table**

**Goal:** Persona attributes in the observable data, for every customer.

**Requirements:** R42, R44

**Dependencies:** Unit 4

**Files:**
- Modify: `src/redflag_sim/world/core.py`: KYC attributes per customer (fixed vocabulary, value, effective date), defaulted from the profile with named draws, and overridable in `add_customer`.
- Modify: `src/redflag_sim/world/export.py`: `COLUMNS` and `DUCKDB_TYPES` for `kyc_attributes`, vocabulary validation and the leak scan.
- Modify: `src/redflag_sim/stage_a/prompts/world_api.md`
- Test: `tests/world/test_kyc_attributes.py`; extend `tests/world/test_export_contract.py`

**Execution note:** Write the invariants and the leak test first.

**Test scenarios:**
- Every customer has its profile type's keys.
- Businesses have no `annual_income`, and individuals have no `employee_count`.
- An unknown key is refused at export.
- A tag in a value is refused.
- Same seed gives identical rows.
- DuckDB loads the table with the right types.
- Customers without a profile get the minimal default keys, and their existing tables are unchanged.

**Verification:** The contract and leak tests pass.

- [ ] **Unit 8: 2A playbook, questions and before/after display; 1A questions**

**Goal:** Type-specific intake questions and approval displays for 1A and 2A.

**Requirements:** R53, R54, R41

**Dependencies:** Units 3, 5, 6, 7

**Files:**
- Create: `src/redflag_sim/playbooks/2A/` (playbook plus fragments; display `before_after`).
- Modify: `src/redflag_sim/playbooks/1A/playbook.yaml`: questions; display `table`.
- Create: `src/redflag_sim/app/ui/displays.py`: `table` and `before_after`. `before_after` shows monthly totals with the baseline phase and the window marked, plus a sentence.
- Modify: `src/redflag_sim/stage_a/scenarios.py`: scenarios carry the display kind and data from observable tables only.
- Modify: `src/redflag_sim/app/ui/pages/meaning.py`, `behavior.py`, `approve.py`: render playbook questions mapped to card parameters or profile picks via `edit_param`, and render the scenario displays.
- Test: `tests/playbooks/test_questions.py`, `tests/app/test_displays.py`; extend `tests/stage_a/test_scenarios.py`

**Approach:**
- **1A asks:** amount band, window, channels.
- **2A asks:**
  - who the customer is: a profile pick, in plain words
  - what's normal for them: a link to that profile's sign-off
  - how big the change is: a ratio
- Questions are about behavior, never about thresholds (R20).

**Test scenarios:**
- A 2A card's meaning page asks the 2A questions, and the answers change its parameters and version.
- A card tagged [1A, 2A] shows deduplicated questions.
- A 2A scenario renders before/after, with the window marked.
- A page text scan finds no tag codes, "type" plus a digit, or "Jev".

**Verification:** AppTests pass, and a non-technical walk-through covers one card each for 1A and 2A.

- [ ] **Unit 9: 2A prototype card through Stage A; 1A card re-tagged**

**Goal:** Prove the full path on a real 2A red flag.

**Requirements:** the success criteria; R40

**Dependencies:** Units 1–8

**Files:**
- Create: `cards/rf_activity_inconsistent_with_occupation/` (via the app; committed after approval).
- Modify: `cards/rf_cash_structuring/card.yaml`: tags [1A] and playbook versions, through a re-approval in the app.
- Test: `tests/cards/test_prototype_cards.py` (static checks)

**Approach:** Live, opt-in and user-approved. Record the results here and use `/ce:compound` for surprises.

**Test scenarios:** Both cards load, list only exported fields, and carry tags, playbook versions and a checked profile hash.

**Verification:** The 2A card is approved, and it passes under two signed-off profiles.

### Phase 4: Foundation for non-transaction red flags

Types 2B, 2C, 3A, 3C, 6 and 7 depend on more than transactions. The evidence can be a shared address, an ownership link, a designation event or a watchlist entry, and the meaning can depend on other customers. Today, evidence, detector citations and card checks are all transaction-only, and Stage A examples are one or two customers. This phase generalizes both before any of those types is built, so later phases add tables and playbooks rather than rework the core. It lands after 2A and before 3A.

The design principle is the one from the overview: whatever a red flag depends on is generated by the world core as observable data, can be planted by an intervention with an evidence tag, and can be read by both the card's check and the detector.

- [ ] **Unit 10: Evidence on any observable row; fact interventions; detector citations beyond transactions**

**Goal:** Red flags can plant, tag, cite and verify non-transaction facts the same way they do transactions.

**Requirements:** R42, R44, R46–R47 (enabling), the origin's isolation rules

**Dependencies:** Unit 7 (a second observable table exists to prove the generalization)

**Files:**
- Modify: `src/redflag_sim/world/core.py`:
  - Every observable table gets a stable opaque row ID column. Transactions keep `txn_id`; `kyc_attributes` gains a row ID.
  - Fact interventions take `evidence=` like transaction interventions do. The first one is `set_kyc(customer, key, value, effective, evidence=None)`. Later phases add `share_party`, `add_event`, `link` and `list_on_watchlist` with the same shape.
  - Evidence tags stay off observable values, as today.
- Modify: `src/redflag_sim/world/export.py`:
  - `answer/evidence.csv` becomes `table, row_id, tag`; transaction rows use `table=transactions`.
  - `EVIDENCE_COLUMNS` is updated, and the leak scan covers all tables.
- Modify: `src/redflag_sim/detect/hit.py`, `detect/runner.py`:
  - `Hit` gains optional `row_refs` (table, row_id), alongside the existing `txn_ids`, `account_ids` and `customer_ids`.
  - A detector may return an `evidence_rows` column of `table:row_id` strings.
  - The runner validates each reference against the IDs that exist in that table, as it does for transaction IDs today.
- Modify: `src/redflag_sim/world/measure.py`, `cards/schema.py`, `stage_a/oracle.py`:
  - A measure spec can name a non-transaction table.
  - The first stats are `distinct_customers_sharing` (for 3A), `days_from_event` (for 6) and `attribute_value`.
  - Each new stat has its existential or universal reading pinned in the schema docs.
- Modify: `src/redflag_sim/stage_a/checks.py`, `stage_a/pipeline.py`: coverage and over-citation work on evidence references across all tables, not just transaction IDs.
- Modify: `src/redflag_sim/stage_a/prompts/world_api.md`, `detector_author.md`: document fact interventions and `evidence_rows`.
- Modify (Stage B, if it has landed): `stage_b/accept.py`, `bundle.py`, `score.py`:
  - The answer key's `evidence_txn_ids` becomes `evidence_refs`, and the bundle's format version goes to 2.
  - Acceptance coverage and investigator evidence Jaccard work over references.
  - Investigator cuts include the non-transaction rows an episode's evidence refers to.
- Test: `tests/world/test_fact_interventions.py`, `tests/detect/test_row_refs.py`, `tests/stage_a/test_checks_row_refs.py`, `tests/world/test_export_contract.py` (extend)

**Approach:**
- Transaction-only cards and detectors keep working unchanged. A transaction row reference is just `transactions:<txn_id>`, and detectors that only return `txn_ids` are still valid.
- The generalization is proven on `kyc_attributes` alone (a 2C-style "planted attribute"). The real tables arrive with their phases.

**Execution note:** Write the invariants, the leak scan and the backward-compatibility tests first.

**Test scenarios:**
- `set_kyc(..., evidence="rf_x")` writes the attribute and an evidence row `kyc_attributes,<row_id>,rf_x`, and the tag appears in no observable value.
- An existing transaction-only example rebuilds with an identical `observable/`. Its `evidence.csv` differs only by the added `table` column.
- A detector citing `kyc_attributes:<id>` validates, and a citation of an unknown row is rejected with a clear message.
- A detector returning only `txn_ids` (the legacy format) still passes Stage A on both prototype cards.
- Coverage fails when a planted attribute isn't cited; over-citation counts non-transaction references.
- `attribute_value` measures a planted attribute, and the oracle evaluates a condition on it.
- Same seed gives identical row IDs in every table.

**Verification:** The prototype cards pass Stage A unchanged, and a fixture card with a planted-attribute condition passes end to end.

- [ ] **Unit 11: Stage A examples inside a small population**

**Goal:** Examples and near-misses for population-dependent types (2B peers, 3A sharing) are built and checked among other customers, not on one or two customers alone.

**Requirements:** R45, R4 (near-misses), the origin's success criterion for background silence

**Dependencies:** Unit 10; Stage B's `BackgroundProvider` protocol and Unit 5's profile-driven provider

**Files:**
- Modify: `src/redflag_sim/world/core.py`: `world.add_population(profile, n, scope)` adds n customers from a profile through the background provider. It uses named draws under `scope`, so the positive and every near-miss of a card share the identical population.
- Modify: `src/redflag_sim/stage_a/examples.py`, `stage_a/prompts/example_author.md`:
  - The playbook declares whether its examples need a population, and its size; the default is none.
  - The example author is told to build the red flag inside it.
  - `check_example_set` verifies that the positive and the near-misses share the same population (same row IDs outside the red flag's own rows).
- Modify: `src/redflag_sim/playbooks/__init__.py`: a `population` field in `playbook.yaml` (size, profiles), merged by `compose` as the largest requirement.
- Modify: `src/redflag_sim/stage_a/checks.py`:
  - Over-citation flags any citation of population customers who aren't part of the evidence.
  - The background check keeps using separate worlds.
- Modify: `src/redflag_sim/app/estimate.py`: example and detector run time scales with the population size.
- Test: `tests/world/test_population.py`, `tests/stage_a/test_population_examples.py`

**Approach:**
- The population stays small (default 20–50 customers), enough for "unusual compared with others" to mean something and fast enough for the sweep.
- Near-misses change only the red flag's own rows. Named draws keep the population byte-identical across examples, which is what makes a near-miss differ from the positive in exactly one condition.
- Detectors for these types must be written to work with populations; the playbook's detector fragment says so.

**Execution note:** Write the population-identity test first.

**Test scenarios:**
- A positive and a near-miss built with the same `scope` have identical population rows in every table.
- A different `scope` gives a different population.
- A detector that cites a population customer outside the evidence fails the over-citation check.
- A planted 2B-style fixture works: one customer's deposits are 4× the peer median, and a near-miss at 1.5× stays silent.
- The playbook population requirement merges as the maximum across tags, and a card with no population requirement builds exactly as today.

**Verification:** The prototype cards are unaffected, and the 2B-style fixture passes Stage A end to end with a population of 30.

## Phased delivery

- **Phase 1 (Units 1–3):** independent of Stage B, so it runs in parallel with Stage B Units 1–4.
- **Phase 2 (Units 4–6):** Unit 4 can land any time. Unit 5's profile-driven background plugs into Stage B Unit 5's protocol, so land Stage B Unit 5 first, or start the provider next to Stage A and move it.
- **Phase 3 (Units 7–9):** type 2A.
- **Phase 4 (Units 10–11):** the foundation for non-transaction red flags: evidence on any table, fact interventions, detector row citations and population-based examples. It lands after 2A and before any later phase. If Stage B has already landed, Unit 10 bumps its bundle format to version 2.
- **Later phases (separate plans, each adding tables and playbooks on top of Phase 4):**
  1. **3A**, after Stage B's combine exists:
     - the `parties` table (always exported)
     - household, apartment and shared-address background realism
     - the "who shares what" display
     - its prototype card

     Its detectors are only meaningful on combined data with background.
  2. **1B/1C/1D:** the R43 party columns, `cash_detail`, instrument codes.
  3. **2B/2C:** peer populations (via Stage B background) and assumed-persona KYC keys.
  4. **3B/3C:** `relationships`, entity types, a flow or ownership display.
  5. **4A/4B:** the jurisdiction list (source and refresh), activity location columns.
  6. **5A/5B:** long histories and performance (R49); seasonality multipliers, applied after the draw.
  7. **6:** the `events` table (R46) and a timeline display.
  8. **7:** the synthetic watchlist plus opt-in real-list matching (R47–R48).

## System-wide impact

- **Interaction graph:**
  - `add_customer(profile=…)` and the business-without-rules error touch every world builder. Existing builders pass `rules=`, and the regression test proves outputs are unchanged.
  - Profile changes flow through re-check → `app.state` → the run guard.
- **Error propagation:**
  - Jev failures fall back silently for the user, and are visible in the audit.
  - Profile errors are world errors that surface in example reports.
- **State lifecycle risks:**
  - Profile versions are immutable rows, never deleted while a card or run references them.
  - Cards store `checked_profile_hash`.
- **API surface parity:**
  - The developer CLI (`intake`, `stage-a`, `run`) accepts a profile-set file.
  - The Stage B generator gets the closed profile list and its generator fragments.
- **Integration coverage:**
  - profile change → re-check → card state → run guard
  - routing → playbook → questions → card parameters

  Both get service-level tests with real SQLite and fake models.

## Risks and dependencies

- **Jev early access and disputed IDs.** It's gated behind the evaluation and fallback, and isn't needed for any user.
- **Third-party egress.** Only public red flag text is sent; the tests assert the payload.
- **Profile realism before sign-off.** The R59 report status keeps uncalibrated defaults visible.
- **Shared files with Stage B.** `world/export.py` (Unit 7) and the background provider overlap. Stage B owns the provider protocol; the export contract test guards `COLUMNS`. Land them as small PRs.

## Documentation and operational notes

- `docs/architecture.md`:
  - routing evaluation and backend choice
  - playbooks
  - profiles, sign-off and re-checks
  - observable baselines and relative parameters
  - `kyc_attributes`
  - fragment isolation
  - the reproducibility record
- `docs/user_guide.md`: the Normal behavior page; the new questions.
- `.env.example`: `JEV_API_KEY`, optional.
- `/ce:compound` after the routing evaluation and after the first re-check that flags a card.

## Review changes (2026-11-12, Fable Advisor)

All 12 of the advisor's findings on the two plans were judged material; the type coverage ones are incorporated here:

- **Finding 9:** relative parameters now reference only observable baselines, using `world.baseline` and baseline-aware `measure_rows`.
- **Finding 10:** profile changes also rerun the examples and sweep for relative cards; cards store the checked profile hash; the run guard enforces it and blocks while a re-check is pending.
- **Finding 11:** an explicit, closed `profile=`; no synonym or model mapping; legacy defaults unchanged; reproducibility includes the package version and profile-set hash; future multipliers are applied after the draw, with stable count selection.
- **Finding 12:**
  - The evaluation comes before Jev, and Jev becomes the default only if it wins.
  - 3A moves to the first later phase, after Stage B's combine.
  - Seasonality and size multipliers and the synonym mapping are cut from v1.
  - Stage B owns the background provider protocol.

## Sources and references

- **Origin document:** [docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md](../brainstorms/2026-11-10-red-flag-type-coverage-requirements.md)
- **Taxonomy:** the user's research vault, `Red_flag_types.md`; summarized in the origin and in `intake/prompts/route.md`
- **Predecessor plan:** [docs/plans/2026-11-09-001-feat-guided-card-approval-local-app-plan.md](2026-11-09-001-feat-guided-card-approval-local-app-plan.md)
- **Companion plan:** [docs/plans/2026-11-11-001-feat-stage-b-episode-generator-plan.md](2026-11-11-001-feat-stage-b-episode-generator-plan.md)
- **External:** [OpenRouter: What is Jev](https://openrouter.ai/blog/insights/what-is-jev/), [Flavio Copes: typed decisions with Jev](https://flaviocopes.com/jev/), [DataCamp: System One models](https://www.datacamp.com/blog/system-one-models-jev), [arXiv 2609.28940](https://arxiv.org/pdf/2609.28940)
