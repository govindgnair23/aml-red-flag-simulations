---
title: "Named-draw world: month-scoped rules, calendar edge cases and near-misses that cannot isolate one condition"
category: logic-errors
date: 2026-10-03
problem_type: logic_error
component: tooling
root_cause: logic_error
resolution_type: code_fix
severity: high
tags: [world-core, named-draws, normal-model, counterfactual-replay, near-miss, depends_on, cards]
---

# Named-draw world: month-scoped rules, calendar edge cases and near-misses that cannot isolate one condition

## Problem

Three separate traps showed up in the normal-model, intervention and near-miss design (Plan 001, R4/R25/R26). None of them was caught by the first test suite.

## 1. Rules propose whole months, so validation must come after range filtering

**Symptom.** `apply_normal_model(customer, start="2025-03-20", ...)` on an account opened 2025-03-20 raised `WorldInvariantError: posting on 2025-03-01 is before account c0/a0 opened (c0/2025-03/salary/pay0)`.

**Root cause.** For counterfactual stability, rules always propose the full calendar month, with draw scope `<customer>/<YYYY-MM>/<rule>`. The world then filters to `[start, end]`. But `ctx.post` validated the open date *while proposing*, before the filter ran.

**Fix.** `RuleContext.check_open_date=False` for normal-model contexts, so `make_posting(..., check_open_date=False)` skips the check. Filtered survivors are always on or after `model.start`, which is itself on or after the account open date. Intervention contexts keep the check.

**Don't** clamp `ctx.start/ctx.end` to the model range instead. That changes `ctx.days()` and therefore which option `ctx.pick` selects, so the first partial month's draws would differ from a full-month run.

## 2. Calendar realism vs. balances

- Payroll on the 1st/15th was "moved to Friday" with `_weekday_on_or_before` and then clamped back with `max(day, ctx.start)`. Result: payroll posted on a **Saturday** at 06:00 (e.g. 2025-02-01).
- Moving payday back to the prior Friday puts the payment in the **previous month**. That payment is filtered out when the model starts on the 1st, so rent overdraws.
- **Fix.** A weekend payday rolls *forward* to Monday, so it stays in its month. Rent moved from the 1st–3rd to the **3rd–5th**, always after the first payroll (Monday the 3rd at the latest). Small opening balances still overdraw if a script spends early. The world API prompt now tells authors to keep a few thousand dollars.

## 3. Near-misses cannot always break exactly one condition

**Symptom.** In the live `rf_funnel_account` run, the example author reported that c1 ("deposits at out-of-area branches") could not be broken alone. c2 ("≥ 2 states") and c3 ("≥ 4 deposits") count only *out-of-area* deposits, so they fail with it. The structuring card has the same shape: c3 counts deposits meeting c1 and c2.

**Fix (user decision).** Conditions declare `depends_on: [earlier ids]`. `Card.dependents(cid)` gives the transitive set. A near-miss for X must keep every condition true except X's dependents, which may also fail. The example-author message lists, for each near-miss, which conditions may fail and which must hold, and `review.md` shows a "May also break" column. Dependencies must reference *earlier* conditions, which rules out cycles.

**Caveat.** A filter-style condition's near-miss cannot catch "detector forgot this filter" if its dependents already fail. The guard there is weaker, and the review makes that visible.

## Prevention

- Mutation-test core filters. Deleting the `replace=` suppression left the original 116 tests green, because the counterfactual test's `dropped` set happened to be empty for its seed. `test_replaced_rule_is_suppressed_inside_window_only` now uses a dense cash rule and fails under that mutation.
- When a test asserts "for each x in set: ...", also assert the set is non-empty.
- Test calendar edges: a model starting mid-month on the open date, weekend paydays, and month boundaries.
- When writing card conditions, ask "can this be false while every other condition is true?" If not, add `depends_on`.
