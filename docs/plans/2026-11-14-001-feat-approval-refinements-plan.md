---
title: "feat: Approval refinements (condition scope, threshold margins, answer order, durations in days)"
type: feat
status: completed
date: 2026-11-14
origin: docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md
---

# feat: Approval refinements

## Overview

The first live approvals in the local app found four problems. This plan fixes them with small, additive card fields and changes to the oracle, the sweep, the prompts and four app pages.

- **Scope (R62).** Every aggregate condition says which transactions it counts. The user confirms it as a plain checklist on Meaning. The detector author, the oracle and measures, and the example author all read the same scope.
- **Firm or approximate thresholds (R63, R64).** Each numeric threshold is firm or approximate with a margin. Inside a margin either result is acceptable: the sweep does not count it as a mistake, and boundary variants for approximate thresholds sit just outside the margin.
- **Answer order and carry-over (R65).** Edge questions come before scenarios. An answer that changes the card is confirmed first, with a warning. After a re-check, "agree" answers carry over for scenarios whose settings and expected result did not change.
- **Durations in days (R66).** One helper formats every duration a person reads. Hours appear only below a day.

## Problem frame

1. **Funnel card, c4.** "Debits from the account … add up to at least 80% of the out-of-area deposits."
   - The committed detector sums every debit (rent and card spend too), so it cites about 20 unrelated transactions in every firing variant (over-citation).
   - The oracle measures only evidence debits (`debit_credit_ratio`). So at `outflow_ratio = 0.79` the detector fires on the ordinary debits and the oracle says "not flagged". That is a detector failure on a boundary that is a judgment call, not a legal line.
   - `docs/solutions/logic-errors/variant-sweep-oracle-span-and-semantics-2026-11-09.md` already records this as an open card-meaning question.
2. **Structuring card.** The user agreed with 7 scenarios, then answered an edge question "yes". `answer_edge` → `set_param(semantics=...)` bumped the card to v3. `_record_answer` saved the edit, the state machine moved the card to `meaning_approved`, and every scenario answer was lost, because `answers` are keyed by card version. There was no warning.
3. **Units.** `cards/render.format_value` shows `rolling_hours` as `value * 24` hours ("168 hours"). The Meaning radio offers "a rolling window of hours". `questions._question` writes "only 135 hours apart".

## Requirements trace

- R62 → Units 1, 2, 3, 5 (scope schema, measures and oracle, prompts, Meaning checklist).
- R63 → Units 1, 3, 5 (precision schema, author prompt, Meaning question).
- R64 → Unit 2 (oracle `either`, sweep outside-margin boundaries, `within_margin` status), Unit 1 (margins recorded on the card), Stage B contract in `docs/architecture.md`.
- R65 → Unit 6 (page order, change warning enforced by the service, carry-over).
- R66 → Unit 4 (shared helper, every person-facing duration).
- Migration → Unit 1 (`unanswered`), Unit 5 (Meaning asks), Unit 6 (gates).
- Regression → Unit 7.

## Scope boundaries

- No Stage B code. Stage B lives on `feat/stage-b-episode-generator`. This plan adds the helper Stage B needs (`oracle.margin_hits`, `Card.margins`) and states the contract (no settings inside a margin; margins in the answer key).
- No change to stored values or semantics for durations (R66 is display only).
- No new card states. `app/state.py` stays the only writer of card state; scope and precision answers are ordinary `edit` events.
- Schema changes are additive and optional on load, so cards on other branches keep loading (`feat/stage-b-episode-generator` and `feat/type-coverage-routing-playbooks` also touch `cards/schema.py`).

## Context and research

### Relevant code

- `cards/schema.py`: `Param` (`value`, `comparison`, `unit`, `semantics`, `why`, `confirmed`; `tolerance` exists but only for `multiple_of` near-round amounts), `Condition`, `Card`, `set_param` (bumps `version`), `rule_warnings`. `to_dict` writes only fields that are set, so new optional fields do not change existing YAML.
- `cards/render.py`: `format_value`, `render_line` (drops a repeated unit after a `days` field).
- `world/measure.py`: `select_rows(rows, spec)` filters by `code` and `direction`; `debit_credit_ratio` is evidence debits / evidence credits.
- `stage_a/examples.realized_settings`, `stage_a/checks.likely_mishandled`, `stage_a/questions._first_last`, `stage_a/scenarios._deciding`: each reads `d.measure` directly. All four must use the scoped measure.
- `stage_a/oracle.py`: `_check` → `ParamCheck(holds, alternative, indeterminate)`; `Verdict.expected` is `fire | silent | None`.
- `stage_a/sweep.py`: `_steps`, `_inside`, `_outside`, `_threshold_variants`, `_pairwise`; `judge` statuses `pass | detector_failure | example_failure | undefined | skipped`.
- `stage_a/checks.overcitation_check`: counts cited non-evidence `txn_ids`; feedback is generic.
- `stage_a/questions.py`: `_question` text with hours; `answer_edge`, `exclude_edge`, `answer_scenario` are pure.
- `stage_a/pipeline.py`: over-citation runs on `o.status == "pass" and o.expected == "fire"` variants, so `within_margin` variants are excluded automatically.
- `app/service.py`: `answer_scenario`, `answer_edge`, `exclude_edge`, `_record_answer` (saves the edit, then the answer under the *old* version), `answers(version)`, `edge_records` (exclusions survive versions), `approval_blockers`, `confirm_meaning`, `start_stage_a`, `run_stage_a_job` (stores the summary per version).
- `app/ui/pages/meaning.py`, `behavior.py`, `edge.py`, `approve.py`, `check.py`; `app/ui/common.NEXT_PAGE`; `app/ui/Home.py` navigation order.
- Prompts: `intake/prompts/card_author.md`, `stage_a/prompts/detector_author.md`, `stage_a/prompts/example_author.md`. Authors receive the card as `dump_card_text(card)`, so new YAML fields reach them without code changes.

### Institutional learnings

- Variant sweep note (2026-11-09): every parameter the oracle does not evaluate is an implicit "assume it holds"; planted-mistake tests must assert both halves (caught by the sweep, missed by near-misses). The funnel c4 caveat is the motivating case here.
- Local app note (2026-11-10): one owner per piece of state. Scope and precision answers go through `_save_edit` → `state.transition(..., "edit")`, never a direct YAML `status:` write.
- Offline-test traps: scripted models run replies back-to-back; put `AIMessage("done")` between attempts.

## Key technical decisions

- **Scope shape.** `Condition.scope = Scope(direction, codes, same_as, question, why)`.
  - `direction` + `codes`: of the money moving in that direction, only these codes count. Rows of the other direction are untouched, so a ratio of scoped debits to evidence credits works without a second field.
  - `same_as: cN` (N in `depends_on`): counts the transactions condition N describes. It adds no filter.
  - Transfers between the customer's own accounts are the `INTERNAL_TRANSFER_*` codes, so "own transfers" is one checklist item, not a separate flag.
- **Which conditions need a scope.** A condition is *aggregate* when it has a typed `count`, `usd` or `ratio` threshold (sums, counts, comparisons of transactions). Deterministic, so migration can tell what is missing.
- **Precision shape.** `Param.precision: firm | approximate`, `Param.margin` (in the parameter's own unit: 0.05 = 5 points for a ratio, dollars for usd, days for days), `Param.precision_why`. Applies to numeric thresholds (`count usd days ratio`, not `multiple_of`).
- **Missing means unanswered, behaves as today.** A card without scope or precision loads. The oracle treats a missing precision as firm and a missing scope as no extra filter, which is today's behavior. `cards.unanswered(card)` lists what is missing; the app refuses `confirm_meaning`, `start_stage_a` and approval until it is answered. An approved card stays approved (and `list_approved_cards` keeps returning it) until someone edits it.
- **Proposals are confirmed by confirming meaning.** The card author proposes scope and precision. On a draft, the Meaning page shows the proposal preselected; "confirm" confirms the whole sentence, as today. No per-field `confirmed` flag is needed.
- **Inside a margin: `either`.** For an approximate threshold, a realized quantity within `value ± margin` gives `ParamCheck(within_margin=True)`. A verdict with no clear failure and at least one within-margin check is `expected = "either"`; `judge` records `within_margin`, not a failure, and runs the detector only for the record. Firm thresholds are unchanged, so `<` vs `<=` and calendar vs. rolling mistakes are still caught.
- **Approximate boundaries sit outside the margin.** `_threshold_variants` probes `value - margin - step` and `value + margin + step` instead of `value - step, value, value + step`. Day-timing extremes are probed only for firm day limits (inside a margin, calendar vs. rolling cannot matter).
- **Over-citation feedback names the scope.** When cited non-evidence transactions fall outside a confirmed scope, the author is told which kinds (for example card purchases, bill payments) the scope leaves out. Kinds only, never transaction data.
- **The change warning is enforced in the service.** `answer_edge` and `exclude_edge` raise `ChangeNeedsConfirmation` when the answer would change the card and `confirm_change` is not set. The page shows the R65 sentence with a confirm button. A UI that forgets the warning cannot change the card silently.
- **Carry-over at the Stage A pass.** When a check passes on version n, each new scenario whose `settings` and `expected` equal a scenario the user agreed with on an earlier version gets an `agree` answer on version n, with `carried_from`. One audit row lists them.
- **One duration helper.** `cards.render.format_duration(hours)` and `format_days(days)`: "7 days", "5 days and 15 hours", "18 hours". Calendar vs. rolling is explained in words on Meaning: "counted by calendar date (Monday to Sunday is 7 days)" and "counted from the exact time (Monday 5 pm to the next Monday 5 pm)".

## Open questions

### Resolved during planning

- *Should the scope also filter the evidence credits in the funnel ratio?* No. The scope has a direction; rows of the other direction pass unchanged, so `debit_credit_ratio` becomes scoped debits / evidence credits.
- *Default margin for old cards?* None (R63). A missing precision is asked on Meaning; until then it behaves as firm.
- *Can a scope mix directions?* Not in v1. The checklist rejects a mix with a plain message.

### Deferred to implementation

- Exact plain labels for each transaction code (kept in one table, `cards.scope.CODE_WORDS`).
- Whether non-evidence, in-scope ordinary activity inside the evidence window should be an example problem. The example author prompt asks to keep it out; a deterministic check can follow if it shows up in live runs.

## Implementation units

- [x] **Unit 1: Scope and precision on the card (schema, migration)**
  - Files: `src/redflag_sim/cards/schema.py`, `src/redflag_sim/cards/scope.py` (new: code labels, `scope_codes`), `src/redflag_sim/cards/__init__.py`, `cards/rf_funnel_account/card.yaml`, `cards/rf_cash_structuring/card.yaml`.
  - `Scope` dataclass; `Condition.scope`, `Condition.aggregate`; `Param.precision`, `margin`, `precision_why`; validation (known codes of the stated direction; `same_as` in `depends_on`; approximate needs a positive margin; precision only on numeric, non-`multiple_of` thresholds).
  - `Card.scope_for(ref)` (follows `same_as`), `Card.measure_for(dimension)` (measure plus scope), `Card.margins()`.
  - `unanswered(card)`: missing scopes and precisions, in plain words. `set_scope(card, cid, ...)`; `set_param(..., precision=, margin=)`. Both bump `version`.
  - Repo cards get scopes (funnel c4: wires, cash withdrawals, ATM, person-to-person) and precisions (funnel 80% approximate ±5 points; everything else firm; the $10,000 CTR amount firm).
  - Tests: `tests/cards/test_scope_and_precision.py`: round-trip, validation errors, `unanswered` on a card without the fields (it still loads), `set_scope` / `set_param(precision=)` bump the version.

- [x] **Unit 2: Oracle, measures and sweep use scope and margins**
  - Files: `src/redflag_sim/world/measure.py` (`select_rows` honours `scope`), `stage_a/examples.py`, `stage_a/checks.py`, `stage_a/questions.py`, `stage_a/scenarios.py` (all via `card.measure_for`), `stage_a/oracle.py` (`within_margin`, `either`, `margin_hits`), `stage_a/sweep.py` (outside-margin boundaries, `within_margin` status, summary count).
  - Over-citation feedback names out-of-scope kinds.
  - Tests: unit tests in `tests/stage_a/test_oracle.py` and `test_sweep.py` additions for margins; measure scope test in `tests/world/test_realized_settings.py`.

- [x] **Unit 3: Prompts**
  - Files: `intake/prompts/card_author.md` (propose a scope per aggregate condition with a plain question; propose firm/approximate with a reason; regulatory amounts firm; no blanket margin), `stage_a/prompts/detector_author.md` (count only scoped codes; `same_as`; implement the threshold as written, margins are for judging only), `stage_a/prompts/example_author.md` (scope, and keep in-scope ordinary activity out of the evidence window; approximate thresholds: choose defaults clearly outside the margin).
  - Intake: strip nothing new (scope and precision are proposals the user confirms on Meaning).
  - Tests: an offline test asserts the detector author's message contains the scope and the precision.

- [x] **Unit 4: Durations in days (R66)**
  - Files: `cards/render.py` (`format_duration`, `format_days`, `SEMANTICS_WORDS`; `format_value` uses them), `stage_a/questions.py` (edge text), `app/ui/pages/meaning.py` (radio words), `stage_a/scenarios.py` (day settings shown in days).
  - Tests: `tests/cards/test_durations.py` (168 h → "7 days", 135 h → "5 days and 15 hours", 18 h → "18 hours", 24 h → "1 day"); `tests/app/test_ui.py` AppTest scan of Meaning (both cards) finds no hour count of 24 or more; the edge question text test in `tests/stage_a/test_questions.py`.

- [x] **Unit 5: Meaning page asks for scope and precision**
  - Files: `app/service.py` (`set_scope`, `edit_param(precision=, margin=)`, `unanswered`, gates in `confirm_meaning`, `start_stage_a`, `approval_blockers`), `app/ui/pages/meaning.py` (checklist per aggregate condition, "the same transactions as condition N" option, "Is 80% a firm line, or roughly 80%?" and "How close is close enough?" with a suggested default; confirm disabled while anything is unanswered), `app/ui/pages/check.py` (points back to Meaning when unanswered).
  - No codes, tags or YAML shown: codes appear only as plain labels.
  - Tests: service tests for the gates and the edits (version bump, state via the state machine); AppTest: a card without scopes shows the checklist and cannot be confirmed until answered.

- [x] **Unit 6: Edge questions first, change warning, carry-over (R65)**
  - Files: `app/ui/Home.py` (Edge questions before Review examples), `app/ui/common.py` (`NEXT_PAGE` for `behavior_review` is Edge questions when any are unresolved; `next_page(card_id)`), `pages/edge.py` (warning plus confirm), `pages/behavior.py` (points to edge questions first; the disagree form shows the warning), `app/service.py` (`ChangeNeedsConfirmation`, `answer_changes_card`, `confirm_change=`, `_carry_over` in `run_stage_a_job`).
  - Tests: service: an edge answer that changes the card is refused without `confirm_change`; after a re-check, agreed scenarios with unchanged settings and expected result are carried over and a changed one is not; AppTest: the edge page shows the warning before saving.

- [x] **Unit 7: Funnel regression fixture**
  - Files: `tests/stage_a/fixtures/funnel_positive.py` (parameterized positive: `n_deposits`, `outflow_ratio`, ordinary rent and card spend in the window), `tests/stage_a/fixtures/funnel_all_debits.sql` (the committed detector: every debit), `tests/stage_a/fixtures/funnel_outflows.sql` (scoped, existing), `tests/stage_a/fixtures/funnel_gt_deposits.sql` (planted `> 4` instead of `>= 4`), `tests/stage_a/test_funnel_regression.py`.
  - Asserts: the all-debits detector over-cites on the positive and the scoped one does not, and the feedback names card purchases and bill payments; at `outflow_ratio = 0.79` the all-debits detector is a detector failure under a firm 80% and `within_margin` under "about 80% ±5 points"; the planted firm `>` mistake is caught at `n_deposits = 4` with c4 approximate.

- [x] **Unit 8: Docs**
  - `docs/architecture.md` (card contract: `scope`, `precision`, `margin`; oracle `either`; sweep boundaries; Local app: gates, warning, carry-over, page order; answer-key `margins`; Stage B rule), `docs/user_guide.md` (Meaning checklist and firm/approximate; edge questions first; durations), the variant sweep solution note (funnel caveat resolved).

## System-wide impact

- Old cards: load unchanged; behavior unchanged until answered. Approved cards stay usable.
- The sweep plan changes only for approximate thresholds; firm-only cards (structuring) plan the same variants as before.
- `answers` gets carried-over rows with a `carried_from` field in the record; the approval audit includes them.

## Risks

- **A scoped detector against unscoped measures.** If ordinary in-scope activity (an ATM withdrawal) falls inside the evidence window, a correct scoped detector counts it and the evidence-only measure does not. Mitigated by the example author prompt; the deterministic check is deferred (see Open questions).
- **Margin too wide** hides real detector mistakes inside it. Margins are the user's choice in plain words, recorded on the card and in the evidence pack.
- **Concurrent schema work.** Fields are optional with defaults and serialized only when set.

## Sources and references

- Requirements R62–R66: `docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md` ("Approval refinements", 2026-11-14).
- `docs/solutions/logic-errors/variant-sweep-oracle-span-and-semantics-2026-11-09.md`
- `docs/solutions/integration-issues/local-app-state-ownership-and-worker-recovery-2026-11-10.md`

## Implementation status (2026-11-14)

All units landed on `feat/approval-refinements`, offline only (fake and scripted models). `uv run pytest` (484 passed) and `uv run ruff check .` pass.

Deviations and notes:

- The committed `cards/rf_funnel_account/detector.sql` and `review.md` are unchanged (the historical prototype that sums every debit). It is kept as the regression fixture `tests/stage_a/fixtures/funnel_all_debits.sql`. The card now carries the scope, so the next Stage A run in the app writes a scoped detector.
- Answering an edge question with the semantics the card already had ("no" on structuring) still confirms it and bumps the version, as before. It now asks first, and the agreed scenarios carry over, so the re-check costs no answers.
- The deterministic "in-scope ordinary activity inside the evidence window" example check is deferred (see Open questions); the example author prompt covers it.

Not verified here (needs live model calls, opt-in): re-running the funnel and structuring cards in the app with a real author model.
