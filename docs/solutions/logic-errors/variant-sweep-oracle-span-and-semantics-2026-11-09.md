---
title: "Variant sweep oracle: span measures vs qualifying subsets, calendar vs rolling windows, and unconfirmed semantics"
category: logic-errors
date: 2026-11-09
problem_type: logic_error
component: tooling
root_cause: logic_error
resolution_type: code_fix
severity: high
tags: [stage-a, sweep, oracle, variation-dimensions, calendar-days, rolling-hours, near-miss, offline-tests, multiple-of, round-amounts]
last_updated: 2026-11-14
---

# Variant sweep oracle: span measures vs qualifying subsets, calendar vs rolling windows, and unconfirmed semantics

## Problem

The variant sweep (Plan 2026-11-09-001, Unit 3, R31) computes each variant's expected verdict from the card parameters and the settings measured in the built world. A few traps showed up in the design. Each one would have made the oracle disagree with a *correct* detector, or let a wrong one through.

## 1. A span over all evidence can't refute "some qualifying subset fits"

**Symptom (found by reasoning through the first plan, before any run).** Cash structuring says "at least 3 deposits within 5 calendar days". Take a variant with 4 deposits spread over 6 days at offsets 0, 2, 3, 5. The span of *all* evidence deposits is 6 days, so the oracle says *silent*. But Mon/Wed/Thu fit inside 5 days, so a correct detector fires.

**Root cause.** `span_days` measures every evidence posting. The condition, though, is existential: some subset of at least `min_count` postings fits the window.

**Fix.**
- When the sweep varies a span dimension, `sweep._pins` pins the count dimensions with the same `code` filter at their minimum (`n_deposits = 3`). Then the measured span *is* the span of the only qualifying subset.
- The oracle still guards the general case. A failed span check with more postings than the minimum is marked `indeterminate`, and the variant is `skipped` rather than judged (`oracle._count_exceeds_minimum`).

## 2. Only within-day timing separates calendar days from rolling hours

The prototype detector used `ts < start + INTERVAL '5 days'` (rolling 120 h), and the card says 5 calendar days. Whole-day variants never tell the two apart. You need a **6-calendar-day span that is under 120 hours**: Monday 17:00 to Saturday 08:00 (111 h). The sweep adds two timing variants per day span:

- `{window_days: v, start 08:00, end 17:00}`: the longest same-span case
- `{window_days: v+1, start 17:00, end 08:00}`: the shortest next-span case

The parameterized positive must accept `<dim>_start_time` / `<dim>_end_time`. The measure reports `<dim>_hours` and the first and last times, so mismatches are visible.

The committed prototype detector is now a test fixture (`tests/stage_a/fixtures/structuring_rolling.sql`) for exactly this planted mistake. It passes all four near-misses and fails only that timing variant.

## 3. Set-but-unconfirmed semantics: follow the card, but still ask

The plan wanted two things that pulled against each other:

- the rolling-window mistake must be caught (so `semantics: calendar_days` must decide the verdict);
- cash structuring must still produce an edge question ("Monday 5pm → Saturday 8am counts?").

**Resolution.** `Param.confirmed` (false for AI- or hand-drafted cards):

- `semantics: None` and the two readings disagree → the verdict is undefined, which becomes an edge question.
- semantics set, not confirmed, and the readings disagree → the verdict follows the card, *and* the variant is listed in `SweepResult.questions` (`Verdict.ambiguous`).
- confirmed (an answer or an explicit edit through `set_param(..., semantics=)`) → no question.

Questions are computed independently of the detector's result. Earlier, questions were taken only from variants that passed, so a failing detector hid the question.

## 4. Offline-test traps

- **ScriptedModel runs replies back-to-back.** In a two-attempt test, `[write(LTE), edit(fix)]` executed *both* replies inside attempt 1, because the agent loop keeps calling the model after each tool result. Put an `AIMessage(content="done")` between the replies of different attempts.
- **The example driver runs under the import guard.** `_example_driver.py` is copied into the sandbox work dir, so its imports are checked. `import inspect` raised `ImportError: import of 'inspect' is not allowed in the sandbox`. Use `example.build.__code__.co_argcount` instead.

## 5. A rule the vocabulary cannot express makes the oracle blame a correct detector (live, 2026-11-10)

**Symptom.** A live card for "many large, round-dollar funds transfers" failed Stage A after all 3 detector attempts on one variant: `wire amount = 10000.01`, expected *flagged*, detector *silent*.

**Root cause.** The detector was right. The card said "at least $10,000" and "a whole multiple of $100". With no way to say "multiple of", the AI wrote the second rule as `comparison: '=='`, `value: 100`. No dimension was linked to it, so the oracle assumed it held and expected *flagged*. A correct detector was then told three times to "fix" correct behavior.

**Fix.**
- Add a `multiple_of` comparison. The `amount` measure now also returns every distinct amount (`<dim>_values`).
- The oracle applies an unlinked `multiple_of` rule to every amount dimension a variant changes; with only min/max known, it reports the rule as undefined.
- The sweep also steps amount thresholds on the round grid (±$100), so boundary cases stay round.
- The author prompt explains each comparison and requires `multiple_of` for round amounts.

**Lesson.** Every parameter the oracle does not evaluate is an implicit "assume it holds". That is safe only when no variant can change the quantity it constrains. When a rule constrains a quantity that another dimension varies, the oracle must evaluate it, or the sweep reports false detector failures. In the UI those look exactly like real ones.

## Prevention

- Planted-mistake tests are the success criterion. Each one asserts both halves: caught by the sweep **on the expected variant and parameter**, and *missed* by the card's committed near-misses (`tests/stage_a/test_sweep.py`).
- Print the full variant table (settings, expected, per-detector status) once when changing the planner. A suite that is "all green on the first run" isn't evidence by itself.
- When adding a measure stat, ask whether the condition is existential (a subset) or universal (all postings). The measure is universal, so pin or mark existential cases.
- Funnel card caveat (resolved 2026-11-14, Plan 2026-11-14-001): c4 summed *all* debits in the window, including rent and card spend, so a boundary variant (`outflow_ratio = 0.79`) fired on ordinary debits while the oracle, which measures evidence debits only, said silent. It was a card-meaning question, now answered on the card: c4 has a confirmed **scope** (wires, cash withdrawals, ATM, person-to-person) that the detector author, the measures (`Card.measure_for`) and the example author all read, and 80% is **approximate** (±5 points), so a result inside the margin is not a mistake. Firm thresholds keep exact boundaries. Regression: `tests/stage_a/test_funnel_regression.py`.

## Related

- [named-draw-world-and-near-miss-edge-cases-2026-10-03.md](named-draw-world-and-near-miss-edge-cases-2026-10-03.md): why near-misses can't isolate filter-style conditions (`depends_on`). The sweep complements them on boundaries.
- [../integration-issues/deep-agents-openai-stage-a-gotchas-2026-10-03.md](../integration-issues/deep-agents-openai-stage-a-gotchas-2026-10-03.md): ScriptedModel and the `edit_file` convention.
