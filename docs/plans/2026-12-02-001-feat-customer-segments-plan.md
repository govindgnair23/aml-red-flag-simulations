---
title: "feat: Customer segments and normal behaviour (project A)"
type: feat
status: completed
date: 2026-12-02
origin: docs/brainstorms/2026-12-02-customer-segments-requirements.md
supersedes: docs/plans/2026-11-11-002-feat-red-flag-type-coverage-plan.md Units 4–5
---

# Customer segments and normal behaviour: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The user picks customer segments suggested for their institution, approves an agent-drafted normal behaviour for each, and Stage B draws episode and background customers, each with a true profile, from those segments.

**Architecture:** A new `segments` package owns a fixed settings vocabulary, versioned segment templates, code-drawn true profiles and the mapping from a true profile to world-core rules. One trusted generation path (`World.add_profiled_customer`) serves the preview, background customers and episode customers. The app stores templates and their check results, and runs pin template versions; a model only drafts templates (data, never code) and never sees cards.

**Tech Stack:** Python 3.13, `uv`, DuckDB detectors via `detect.run_detector`, Streamlit app (`app/ui`), SQLite store (`app/store.py`), LangChain Deep Agents author backend (`stage_a.backends`).

**Spec:** [docs/brainstorms/2026-12-02-customer-segments-requirements.md](../brainstorms/2026-12-02-customer-segments-requirements.md) (R83–R97). Read it with this plan.

## Global Constraints

- Use `uv` for everything (`uv run pytest`, `uv run ruff check .`); never pip.
- Never let a red flag name, role or evidence tag reach an observable column, ID or customer attribute; segment IDs, setting keys and fact values come from the fixed vocabulary, never from the model or cards.
- The drafting agent never sees cards, their thresholds or detectors; planned red flags reach it only as activity kinds computed by code (R86).
- A run never changes normal: with the seed and segments fixed, adding or removing a compatible red flag leaves every ordinary customer's rows byte-identical (R92a).
- **Seed contract (R92a).** For runs with segments, the background seed and the shared branch seed derive from `spec.seed` only (`derive_effective_seed(spec.seed, {"purpose": ...}, "", 0)`), never from `run_id` or flags; runs without segments keep today's derivation so old runs resume unchanged.
- World core, true-profile draws, activity generation, checks and export are deterministic and free of side effects outside their output directory (R97).
- Model-written code runs only through the sandbox runner; templates are data, validated by code.
- Approval happens only in the app (`Service`); never set `approved` by editing files.
- Stage A examples and Stage A's fixed background worlds keep `DEFAULT_RETAIL_RULES` / `DEFAULT_SMALL_BUSINESS_RULES` and stay byte-identical (R94a).
- Live model runs are opt-in; tests use fake models only.
- Keep docs-only and code commits separate; imperative commit subjects ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A template whose costs outrun its income** (user widens payroll or rent): a business overdraws, as the background did before 2026-11-26. Expect `validate_template` to refuse it in plain words, and a 300-seed sweep to find no overdraft for every built-in and fixture template (Task 2).
2. **A setting the institution can't serve** (wires switched off, a cash-share above what the deposit limits allow): expect drafting and adjusting to refuse with the reason, and an institution change to flag an approved template (Tasks 1, 6).
3. **Malformed user adjustments** (low above high, a negative share, shares summing past 100%, an unknown country code): expect a plain refusal and no new version (Task 1).
4. **A run whose red flags fit only some chosen segments, or none**: expect each flag allocated only to segments it fits, and an offer to widen each segment that lacks the activity (R92a); declining leaves the flag out of that segment, and a flag left in no segment is refused with the reason (Tasks 4, 6, 8).
5. **An episode script that creates a bank customer without a slot profile, or changes a profiled customer's ordinary activity**: expect `check_episode` to report it as generator feedback, never silent acceptance (Task 4).

---

### Task 1: Settings vocabulary and segment templates

**Files:**
- Create: `src/redflag_sim/segments/__init__.py`, `src/redflag_sim/segments/vocabulary.py`, `src/redflag_sim/segments/template.py`
- Test: `tests/segments/test_template.py`

**Interfaces:**
- Produces:
  - `vocabulary.SETTINGS: dict[str, Setting]`, `Setting(key: str, label: str, kind: Literal["range", "choice", "countries"], unit: str, customer_types: frozenset[str], kinds: frozenset[str], choices: tuple[str, ...] = ())`. `kinds` are activity kinds: transaction codes from `world.codes.CODES` plus `"FOREIGN"`.
  - First vocabulary (keys exactly): individual: `monthly_income` ($), `income_source` (choice: `salary`, `hourly`, `self_employed`, `benefits`, `pension`), `cash_income_share` (% of income by value), `card_purchases_per_month`, `atm_withdrawals_per_month`, `housing_payment` ($), `check_deposits_per_month`, `foreign_wires_per_year`, `foreign_countries`, `years_as_customer`; business: `monthly_revenue` ($), `cash_share_of_receipts`, `card_share_of_receipts`, `check_share_of_receipts` (% of gross receipts by value), `employees`, `regular_suppliers`, `foreign_supplier_share` (% of supplier payments by value), `foreign_countries`, `rent` ($), `seasonality` (choice: `none`, `summer_peak`, `winter_peak`, `year_end_peak`), `years_trading`.
  - `vocabulary.INDUSTRIES: tuple[str, ...]` and `vocabulary.OCCUPATIONS: tuple[str, ...]`: the only values that can reach the observable `occupation_or_industry` column (about 30 each, neutral words such as `restaurant`, `hardware store`, `nurse`).
  - `template.SegmentTemplate(segment_id: str, version: int, name: str, description: str, customer_type: str, industries: tuple[str, ...], settings: Mapping[str, Range | tuple[str, ...]], planned_kinds: frozenset[str])` with `Range(low: float, high: float)`; `from_dict(data) -> SegmentTemplate`, `to_dict() -> dict`, `sha256() -> str` (content without `version`), `kinds() -> frozenset[str]` (activity kinds the settings generate at a non-zero rate).
  - `template.validate_template(t: SegmentTemplate, institution: Profile) -> list[str]`: plain-language problems; empty means valid.
  - `template.TemplateError(ValueError)` raised by `from_dict` for unknown keys or kinds.

- [x] **Step 1: Write the failing tests** in `tests/segments/test_template.py`:
  - `test_round_trip_and_hash_ignore_version`: `from_dict(t.to_dict()) == t`; `t.sha256() == replace(t, version=9).sha256()`.
  - `test_unknown_setting_is_refused`: a key `"crypto_share"` raises `TemplateError` naming it.
  - `test_industries_outside_the_vocabulary_are_refused`: `industries=("structuring front",)` raises `TemplateError` (isolation: model text never reaches `customers.csv`).
  - `test_a_business_setting_on_an_individual_segment_is_refused`.
  - `test_low_above_high_negative_and_overfull_shares_are_problems`: `Range(5, 1)`, a share `Range(-0.1, 0.2)`, and cash+card+check shares with lows summing past 1.0 each give one problem naming the setting's label.
  - `test_unknown_country_is_a_problem`: `foreign_countries=("ZZ",)`.
  - `test_costs_above_revenue_is_a_problem`: `rent` low + `employees` low × payroll per head above `monthly_revenue` high gives "costs can exceed revenue".
  - `test_a_kind_the_institution_does_not_offer_is_a_problem`: `foreign_supplier_share > 0` with `WIRE_OUT` not offered.
  - `test_planned_kinds_must_be_generated`: `planned_kinds={"FOREIGN"}` with `foreign_supplier_share=Range(0, 0)` gives "planned foreign activity never happens".
  - `test_kinds_follow_the_settings`: a business with `cash_share_of_receipts` above zero includes `CASH_DEPOSIT`; with `foreign_supplier_share` above zero includes `WIRE_OUT` and `FOREIGN`.

- [x] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/segments/test_template.py -q`
Expected: FAIL (module not found)

- [x] **Step 3: Implement `vocabulary.py` and `template.py`** as in Interfaces. Payroll per head is a vocabulary constant (`PAYROLL_PER_EMPLOYEE = Range(2_800, 4_200)` per month). Countries are checked against an ISO-3166 alpha-2 tuple in `vocabulary.COUNTRIES`.

- [x] **Step 4: Run the tests**

Run: `uv run pytest tests/segments -q`
Expected: PASS

- [x] **Step 5: Commit** (`Add segment settings vocabulary and templates`)

### Task 2: True profiles, activity and the one generation path

**Files:**
- Create: `src/redflag_sim/segments/truth.py`, `src/redflag_sim/segments/activity.py`, `src/redflag_sim/segments/verify.py`
- Modify: `src/redflag_sim/world/rules.py` (new rules `Receipts`, `SupplierPayments`, `ForeignWires`), `src/redflag_sim/world/core.py` (`add_profiled_customer`, `true_profiles`), `src/redflag_sim/world/export.py` (writes `answer/true_profiles.json`)
- Test: `tests/segments/test_truth_and_activity.py`, `tests/world/test_profiled_customer.py`

**Interfaces:**
- Consumes: `SegmentTemplate`, `Range`, `SETTINGS` (Task 1).
- Produces:
  - `truth.TrueProfile(profile_id: str, segment_id: str, template_version: int, customer_type: str, industry: str, facts: Mapping[str, float | str | tuple[str, ...]])`; `to_dict()`, `from_dict()`. `profile_id` is a neutral token, never derived from cards.
  - `truth.draw_true_profile(world: World, template: SegmentTemplate, key: str) -> TrueProfile`: named draws `"{key}/fact/{setting}"`, drawn **jointly** so every profile is feasible: revenue (or income) first; receipt shares drawn then normalised to sum to 1; payroll, suppliers and rent drawn as shares of revenue and capped so monthly costs are at most 85% of revenue; choices by `Choice`. The profile also fixes an opening balance of at least two months of costs (opening liquidity).
  - `activity.GENERATION_RULES_VERSION = 1`.
  - `activity.rules_for(profile: TrueProfile) -> tuple[Rule, ...]`: maps facts to rules. Monthly variation uses the context's per-period draws; stable facts come from the profile only. Rules keep today's names where they play the same part (`salary`, `rent`, `card_spend`, `cash_deposits`, `atm_withdrawals`, `card_settlements`, `supplier_payments`, `staff_payroll`), so an intervention's `replace=` keeps working on profiled customers.
  - `activity.declared_fields(profile: TrueProfile) -> dict[str, Any]`: `occupation` (the industry or income source) and `expected_monthly_volume` rounded **down to a band**: the nearest lower multiple of $5,000 for businesses and $1,000 for individuals (R93a).
  - `World.add_profiled_customer(profile: TrueProfile | Mapping, *, history_start: date, end: date) -> Customer`: adds the customer with `declared_fields`, opens its account(s) on or before `history_start`, attaches `rules_for(profile)` through `apply_normal_model`, and records the profile in `World.true_profiles: dict[str, TrueProfile]` keyed by `customer_id`.
  - `export` writes `answer/true_profiles.json` (`{customer_id: profile.to_dict()}`), only when the world has true profiles.
  - `verify.realized(rows: Sequence[Mapping[str, str]], account_ids: Collection[str], *, exclude: Sequence[tuple[date, date]] = ()) -> dict[str, float]` and `verify.mismatches(profile: TrueProfile, rows, account_ids, *, exclude=(), tolerance: float = 0.25) -> list[str]`: shares, monthly totals and counts measured on the customer's own accounts' exported rows, whole months only, skipping the given windows, compared with the facts. Postings the institution dropped count as mismatches, never as silent gaps.

- [x] **Step 1: Write the failing tests:**
  - `test_same_seed_same_profile_and_rows`: two worlds with seed 7 give identical `true_profiles.json` and `transactions.csv` bytes.
  - `test_facts_stay_inside_the_template_ranges` over 200 draws.
  - `test_realized_activity_matches_the_facts`: for a restaurant fixture template, 50 seeds, `verify.mismatches` is empty for every customer.
  - `test_declared_volume_is_a_band_not_the_truth`: `expected_monthly_volume % 5000 == 0` for businesses and it never equals the drawn revenue unless that's already a multiple.
  - `test_no_business_overdraws_over_300_seeds` for the fixture templates (Review Focus 1), including histories starting mid-month.
  - `test_extreme_template_corners_are_feasible`: every combination of range ends gives shares summing to 1 and costs at most 85% of revenue.
  - `test_a_binding_daily_deposit_cap_is_a_mismatch`: a cash share the institution's daily cash limit can't carry is reported.
  - `test_profile_rules_keep_replaceable_names`: an intervention with `replace="cash_deposits"` on a profiled restaurant builds.
  - `test_postings_the_institution_forbids_are_dropped_and_reported`: with `CHECK_DEPOSIT` off, `verify.mismatches` names check share, rather than the world raising.
  - `test_existing_defaults_are_untouched`: the committed Stage A example and `background_worlds` rebuild byte-identically (hash the CSVs before and after).
  - `test_true_profiles_hold_no_flag_words`: scanning `true_profiles.json` for every repo card id and tag finds nothing.

- [x] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/segments tests/world/test_profiled_customer.py -q`
Expected: FAIL

- [x] **Step 3: Implement** the three rules, `truth.py`, `activity.py`, `verify.py`, the `World` method and the export. `SupplierPayments` draws its supplier names once per customer (stable draws), so `regular_suppliers` is a real recurring count. `Receipts` splits monthly revenue into cash, card settlements and checks by the drawn shares, scaled by the seasonality factor for the month (`summer_peak` ×1.3 Jun–Aug, `winter_peak` ×1.3 Dec–Feb, `year_end_peak` ×1.4 Nov–Dec, else ×1.0).

- [x] **Step 4: Run the tests**

Run: `uv run pytest tests/segments tests/world -q`
Expected: PASS

- [x] **Step 5: Commit** (`Draw true profiles and generate activity from them`)

### Task 3: Built-in segments and the segment background

**Files:**
- Create: `src/redflag_sim/segments/builtin/retail_salaried.yaml`, `src/redflag_sim/segments/builtin/small_business.yaml`, `src/redflag_sim/segments/builtin.py`, `src/redflag_sim/stage_b/background_segments.py`
- Test: `tests/stage_b/test_background_segments.py`

**Interfaces:**
- Consumes: Task 1–2 interfaces; `stage_b.background.BackgroundProvider`.
- Produces:
  - `builtin.BUILTIN: dict[str, SegmentTemplate]` with ids `retail_salaried`, `small_business`, version 1, set to today's default behaviour's ranges (salary $3,000–$6,000/month; business revenue $15,000–$30,000 with about 10% cash).
  - `SegmentBackground(templates: Sequence[SegmentTemplate])` implementing `populate(world, *, size, start, end)`: customer `i` gets template `i % len(templates)` (templates sorted by `segment_id`), profile key `f"background/{segment_id}/{i}"`, `history_start = start`.

- [x] **Step 1: Write the failing tests:**
  - `test_builtins_validate_against_the_default_institution`.
  - `test_builtins_never_overdraw_over_300_seeds` (Review Focus 1).
  - `test_background_is_identical_whatever_the_red_flags_and_run_id` (R92a): two `RunSpec`s with **different `run_id`s**, the same seed, period, institution and templates, one with an extra compatible flag, produce byte-identical `background/observable/*.csv` (all four tables) and `answer/true_profiles.json`.
  - `test_runs_without_segments_keep_the_old_seeds`: a spec with no segments derives the same background and branch seeds as before.
  - `test_every_background_customer_has_a_true_profile`.
  - `test_customers_are_spread_over_the_templates`: with two templates and size 10, five each.

- [x] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/stage_b/test_background_segments.py -q`
Expected: FAIL

- [x] **Step 3: Implement** the YAML files, `builtin.py` (loads them with `SegmentTemplate.from_dict`) and `SegmentBackground`.

- [x] **Step 4: Run the tests**

Run: `uv run pytest tests/stage_b -q`
Expected: PASS

- [x] **Step 5: Commit** (`Add built-in segments and a segment background provider`)

### Task 4: Stage B runs on segments

**Files:**
- Modify: `src/redflag_sim/stage_b/spec.py` (`RunSpec.segments`, `Slot.segment_id`, `Slot.profiles`), `src/redflag_sim/stage_b/allocate.py`, `src/redflag_sim/stage_b/pipeline.py`, `src/redflag_sim/stage_b/generator.py`, `src/redflag_sim/stage_b/tools.py`, `src/redflag_sim/stage_b/episode.py` (`run_build(..., profiles=)`), `src/redflag_sim/stage_b/_episode_driver.py`, `src/redflag_sim/world/core.py` (`use_slot_profiles`, index-based `add_profiled_customer`), `src/redflag_sim/stage_b/combine.py`, `src/redflag_sim/stage_b/bundle.py`, `src/redflag_sim/stage_b/report.py`, `src/redflag_sim/stage_b/prompts/generator.md`, `src/redflag_sim/stage_a/prompts/world_api.md` (documents `add_profiled_customer`)
- Create: `src/redflag_sim/segments/fit.py`
- Test: `tests/stage_b/test_segment_runs.py`

**Interfaces:**
- Consumes: Tasks 1–3; `institution_cards._condition_codes`.
- Produces:
  - `fit.condition_kinds(card: Card) -> list[frozenset[str]]`: per condition, the alternative codes it can count (`_condition_codes`); a condition is met by **any one** of them. `"FOREIGN"` joins a condition only when one of its dimensions' measures sets a non-US `counterparty_country` (no repo card does yet). Cards carry no customer-type constraint, so fit is by activity only.
  - `fit.activity_kinds(card) -> frozenset[str]`: the union, used only to tell the drafting agent what to include (Task 7).
  - `fit.fits(card: Card, template: SegmentTemplate) -> list[str]`: plain reasons it doesn't fit, one per condition none of whose alternatives the template generates (`"Small restaurants have no wires or ACH payments out in their normal activity."`); empty means it fits.
  - `fit.supported(card, template, condition_id) -> frozenset[str]`: the alternatives the template generates; the allocator restricts the slot's settings to them (a funnel outflow becomes a wire only in a segment without ACH).
  - `RunSpec.segments: tuple[SegmentRef, ...] = ()`, `SegmentRef(segment_id: str, version: int, sha256: str)`; `to_dict`/`from_dict` omit or default it, so old run directories still load and resume with `DefaultBackground`.
  - `Slot.segment_id: str | None = None`, `Slot.profiles: tuple[dict, ...] = ()` (up to `MAX_SLOT_PROFILES = 3` true profiles, drawn by the planner with key `f"slot/{index}/profile/{n}"`).
  - **Profiles reach the sandbox as a pinned build input.** `run_build(..., profiles: Sequence[dict] = ())` writes `inputs/profiles.json`; `_episode_driver.py` calls `use_slot_profiles("inputs/profiles.json")` before importing the script, as it does for the institution. The script calls `world.add_profiled_customer(n, history_start=..., end=...)` with an index into those profiles; each index can be used once (reuse raises `WorldInvariantError`). The generator's `run_episode` tool and the judged build both pass exactly the slot's profiles; the bundle keeps them as `scripts/<episode_id>.profiles.json` for replay.
  - `run_stage_b(..., segments: Sequence[SegmentTemplate] = ())`: pins `segments.json` like `cards.json`; refuses with `RunError` when the pinned shas differ on resume; uses `SegmentBackground(segments)` when segments are given.
  - The allocator places flags into slots only together with a segment every flag in the slot fits (a multi-flag slot whose flags share no segment is re-placed or relaxed), and balances a flag's repeated placements round-robin over its eligible segments, ties broken by a named draw. A flag fitting none of the run's segments raises `AllocationError` naming the flag's plain name and the reasons.
  - `check_episode` adds `_profile_problems(slot, run)`: every bank customer in the episode world must have been created from a distinct slot profile, and `verify.mismatches` on that customer's own accounts, skipping **every** intervention window in the episode (a linked customer's activity may change during another customer's window), must be empty. Problems are phrased as generator feedback.
  - Bundle: `answer/true_profiles.json` merged from all sources; `manifest.json` gains `segments` (id, version, sha) and `generation_rules_version`; the report names each template version used (R88).

- [x] **Step 1: Write the failing tests:**
  - `test_activity_kinds_of_the_repo_cards`: structuring gives `{"CASH_DEPOSIT"}`; the funnel card's kinds include its debit and credit codes.
  - `test_a_flag_is_only_allocated_to_segments_it_fits` and `test_a_flag_fitting_no_segment_is_refused_with_the_reason` (Review Focus 4).
  - `test_slot_profiles_are_drawn_from_the_slot_segment_and_reproducible`.
  - `test_a_funnel_slot_in_a_wire_only_segment_uses_wire_outflows`, `test_two_flags_with_disjoint_segments_never_share_a_slot`, `test_repeated_placements_are_balanced_over_segments`.
  - `test_the_sandbox_gets_only_the_slot_profiles`: the judged build's inputs hold this slot's profiles and nothing else (no other slot's profiles, no detectors); reusing an index fails; the bundle's script replays from `scripts/<episode_id>.profiles.json` to identical rows.
  - `test_an_episode_customer_without_a_slot_profile_is_feedback` and `test_changed_ordinary_activity_is_feedback` (Review Focus 5), using fixture episode scripts through `run_episode` under the sandbox (`needs_os_sandbox`).
  - `test_flags_do_not_change_ordinary_customers` (R92a): two fixture runs with different `run_id`s, the same seed and segments, one with an extra compatible flag, give byte-identical rows for every background customer.
  - `test_true_profiles_reach_the_answer_key_only`: `answer/true_profiles.json` exists; nothing under `observable/` or `investigator/` contains a profile key or a `profile_id`.
  - `test_a_run_without_segments_still_works_and_resumes`: an old-format `spec.json` loads and the fixture e2e run completes with `DefaultBackground`.

- [x] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/stage_b/test_segment_runs.py -q`
Expected: FAIL

- [x] **Step 3: Implement** as in Interfaces. The generator's `slot.json` gains `profiles`; the prompt tells it to create every bank customer with `world.add_profiled_customer(slot["profiles"][n], history_start=..., end=...)` and never to call `apply_normal_model` for them. The generator sees only these profiles, never other customers' profiles or detectors.

- [x] **Step 4: Run the Stage B and Stage A suites**

Run: `uv run pytest tests/stage_b tests/stage_a -q`
Expected: PASS

- [x] **Step 5: Commit** (`Run Stage B on customer segments`)

### Task 5: Checking templates against approved detectors

**Files:**
- Create: `src/redflag_sim/segments/checks.py`
- Modify: `src/redflag_sim/world/core.py` (`use_normal_override`), `src/redflag_sim/stage_b/_episode_driver.py` (loads `inputs/normal_override.json` when present), `src/redflag_sim/stage_b/episode.py` (`run_build(..., normal_override=)`)
- Test: `tests/segments/test_checks.py`

**Interfaces:**
- Consumes: Tasks 1–3; `detect.run_detector`, `stage_b.accept.ApprovedDetector`, `stage_a.checks.overcitation_check`.
- Produces:
  - `Clash(flag_id: str, segment_ids: tuple[str, ...], kind: Literal["fires_on_ordinary", "cites_ordinary", "replay_failed", "detector_error", "positive_silent"], example: str)` where `example` is a plain sentence with the ordinary customer's activity or the failure.
  - **Positive replay contract.** The card's committed positive runs in the sandbox with a second build input, `inputs/normal_override.json` (a true profile drawn from the template). While it's set, `World.apply_normal_model(customer, rules=None)` for the planted customer uses `rules_for(override)` instead of the retail default, so the planted account carries the segment's ordinary activity and the positive's `replace=` names still resolve (Task 2). A detector citing any ordinary row on that account is `cites_ordinary`; a failed build, a detector error or a silent positive are reported as their own kinds, not skipped.
  - `check_segments(detectors: Sequence[ApprovedDetector], templates: Sequence[SegmentTemplate], institution: Profile, work_dir: Path, *, seeds: tuple[int, ...] = (11, 12, 13), size: int = 30) -> list[Clash]`: for each template alone and for the given templates mixed, builds `size` customers per seed with `SegmentBackground` over Stage A's `BACKGROUND_PERIOD` and runs **every approved detector** (Stage B's final check runs them all, so an unselected card that fires on ordinary customers would fail the run); then replays each card's positive under the replay contract.
  - `check_key(detectors: Sequence[tuple[str, int, str]], templates: Sequence[tuple[str, int, str]], institution_version: int, institution_sha: str) -> str`: a hash over every (flag_id, card version, detector sha), every (segment_id, version, sha) in the set, the institution version and sha, and `activity.GENERATION_RULES_VERSION`.

- [x] **Step 1: Write the failing tests:**
  - `test_a_detector_that_fires_on_ordinary_customers_is_a_clash`: a planted fixture detector selecting every `CASH_DEPOSIT` over $1,000 clashes with a cash-heavy template, with an example sentence.
  - `test_a_silent_detector_has_no_clash` (structuring detector over `retail_salaried`).
  - `test_mixed_populations_are_checked`: a detector firing only on cross-customer transfers clashes only in the mixed population.
  - `test_overciting_ordinary_rows_is_a_clash`: a detector that cites one extra ordinary cash deposit **on the planted account** is `cites_ordinary`.
  - `test_replay_failures_are_reported_not_skipped`: a positive that fails to build, a detector that errors and a detector that stays silent on the positive each give their own kind.
  - `test_no_resampling`: the same inputs always give the same clashes (no retry loop).

- [x] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/segments/test_checks.py -q`
Expected: FAIL

- [x] **Step 3: Implement `checks.py`.**

- [x] **Step 4: Run the tests**

Run: `uv run pytest tests/segments -q`
Expected: PASS

- [x] **Step 5: Commit** (`Check segment templates against approved detectors`)

### Task 6: App store and service for segments

**Files:**
- Modify: `src/redflag_sim/app/store.py` (tables `segments`, `segment_checks`), `src/redflag_sim/app/service.py`, `src/redflag_sim/app/jobs.py` (kind `segment_check`), `src/redflag_sim/cli.py` (`run` accepts `--segments id[,id]`)
- Test: `tests/app/test_segments_service.py`

**Interfaces:**
- Consumes: Tasks 1–5.
- Produces:
  - Table `segments(segment_id TEXT, version INTEGER, name TEXT, template TEXT, sha256 TEXT, state TEXT, created TEXT, approved_by TEXT, approved_at TEXT, PRIMARY KEY(segment_id, version))`; `state` is `draft`, `approved`, `needs_review` or `retired`. Table `segment_checks(check_key TEXT PRIMARY KEY, flag_id TEXT, segment_id TEXT, segment_version INTEGER, result TEXT, detail TEXT, created TEXT)`.
  - Settings key `institution_about`: `{"revision": int, "kind": "community"|"regional"|"large", "lines": [..]}`, set by `Service.save_institution_about(session, kind, lines)` (each save bumps `revision` and is audited). It sits outside `Profile`, so it never changes the generation hash (an amendment to R83, recorded in the requirements); each draft records the `about_revision` it was drafted from.
  - `Service.segments() -> list[dict]`, `segment(segment_id, version: int | None = None) -> SegmentTemplate` (latest when `version` is None; runs and resume always pass the pinned version), `save_draft(session, template) -> int` (new version, `validate_template` problems raise `AppError` listing them), `adjust_segment(session, segment_id, key, value) -> int`, `approve_segment(session, segment_id) -> int` (submits `segment_check`), `segment_preview(segment_id, *, seed: int = 1) -> Preview` with `Preview(summary: list[str], month: list[dict], year: list[tuple[str, float]])` built in-process via `add_profiled_customer` (no model calls), `approved_segments() -> list[SegmentTemplate]`, `segment_clashes(flag_ids, segment_ids) -> list[str]`.
  - `ensure_builtin_segments()`: inserts `BUILTIN` as `draft` version 1 on first start (R94a).
  - Approving a card or a template, and saving the institution, queue a fresh `segment_check` over every approved detector and every approved template (alone and mixed).
  - `_write_institution` also marks approved templates whose `validate_template` now fails as `needs_review` (R96a).
  - **Widening offers (R92a, the user's middle path).** `start_run` raises `NeedsWidening(offers: list[WideningOffer])` before any other refusal about fit, with `WideningOffer(segment_id: str, flag_id: str, missing: tuple[str, ...], message: str)` and `message` in plain words ("Small restaurants don't send foreign wires. Add rare ordinary foreign supplier wires to their normal?"). `Service.widen_segment(session, segment_id, flag_id) -> int` queues a `segment_draft` job that redrafts from the current approved version with `planned_kinds` widened by the missing kinds (the author still gets kinds only); the result is a new **draft** version the user reviews and approves, with its checks, before the run can start. `start_run(..., left_out: Mapping[str, Sequence[str]] = {})` records a "No": `left_out[flag_id]` lists segments that flag must not be placed in; the allocator honours it.
  - `start_run(..., segment_ids: list[str])` and `redflag-sim run --segments` are refused when the list is empty, a segment isn't approved, a flag is left in no segment (`fit.fits` reasons plus the user's "No"s), or there is no **successful** `segment_checks` row for the exact `check_key` of (all approved detectors, the chosen templates' pinned versions, the current institution); a pending check says "still checking", a clash shows its example. `run_stage_b_job` and resume load the pinned template versions, never the latest.

- [x] **Step 1: Write the failing tests:**
  - `test_saving_needs_a_session_and_a_valid_template` (Review Focus 3).
  - `test_versions_are_frozen_and_adjusting_makes_a_new_version`.
  - `test_approval_submits_one_check_and_a_clash_blocks_the_pairing`: with a fake clashing detector, `start_run` naming that flag and segment is refused with the plain example; another segment still runs.
  - `test_a_missing_activity_offers_widening`: a foreign-wire fixture card with a domestic segment raises `NeedsWidening` with one offer naming the segment and the activity; nothing is created.
  - `test_yes_makes_a_draft_version_that_needs_approval`: `widen_segment` queues one draft job; until the new version is approved and checked, `start_run` still offers or refuses; afterwards it starts and pins the new version.
  - `test_no_leaves_the_flag_out_of_that_segment`: with `left_out`, the run starts and no slot puts that flag in that segment; with every segment declined, the start is refused with the reason.
  - `test_widening_never_changes_an_earlier_run`: a run pinned to v1 resumes on v1 after v2 is approved.
  - `test_a_pending_check_blocks_the_run` and `test_a_missing_check_blocks_the_run`.
  - `test_an_unselected_clashing_card_blocks_the_run` (the final check would fail on it).
  - `test_a_mixed_only_clash_blocks_only_that_mix`.
  - `test_resume_uses_v1_after_v2_is_approved`.
  - `test_the_cli_applies_the_same_check_gate`.
  - `test_an_institution_change_flags_templates_it_breaks` (Review Focus 2).
  - `test_builtins_appear_as_drafts_needing_one_approval`.
  - `test_the_preview_makes_no_model_calls` (fake author records zero calls).
  - `test_institution_about_does_not_change_the_profile_hash`.
  - `test_a_run_pins_its_segments_and_the_bundle_names_them`.

- [x] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/app/test_segments_service.py -q`
Expected: FAIL

- [x] **Step 3: Implement** as in Interfaces, following `start_stage_a` / `run_stage_a_job` for the job and `approve` for audit rows (`segment_saved`, `segment_approved`, `segment_needs_review`).

- [x] **Step 4: Run the app suite**

Run: `uv run pytest tests/app -q`
Expected: PASS

- [x] **Step 5: Commit** (`Store, approve and check customer segments in the app`)

### Task 7: The segment author (suggest, draft, ask me more)

**Files:**
- Create: `src/redflag_sim/segments/author.py`, `src/redflag_sim/segments/prompts/suggest.md`, `src/redflag_sim/segments/prompts/draft.md`, `src/redflag_sim/segments/prompts/questions.md`
- Modify: `src/redflag_sim/app/service.py` (jobs), `src/redflag_sim/app/jobs.py` (kinds `segment_suggest`, `segment_draft`, `segment_questions`)
- Test: `tests/segments/test_author.py`

**Interfaces:**
- Consumes: `SETTINGS`, `SegmentTemplate`, `validate_template`, `fit.activity_kinds`, `AuthorBackend` (`stage_a.backends`).
- Produces:
  - `suggest_segments(about: dict, institution: Profile, backend: AuthorBackend, workspace: Path) -> list[Suggestion]`, `Suggestion(name: str, description: str, expressible: bool, reason: str)`; 3–8 items, from `suggestions.json` the author writes.
  - `draft_template(name: str, description: str, about: dict, institution: Profile, planned_kinds: frozenset[str], backend: AuthorBackend, workspace: Path, *, answers: Mapping[str, str] = {}) -> SegmentTemplate`: the author writes `template.json`; code validates it and gives the author up to 2 repair rounds with `validate_template` problems, as `intake/author.py` does.
  - `questions_for(template: SegmentTemplate, about: dict, backend, workspace) -> list[Question]`, `Question(setting: str, text: str)`; answers go back through `draft_template(..., answers=...)`.
  - `Service.suggest_segments(session)`, `draft_segment(session, name, description, planned_card_ids)`, `ask_more(session, segment_id)`, `answer_questions(session, segment_id, answers)`; `planned_card_ids` may name **any card in the app, approved or not** (R92: red flag statements are enough; a pasted statement becomes a draft card through Add red flags first). They become `planned_kinds` through `fit.activity_kinds` on each card's current version in the service, so the author receives kinds only.
  - `draft_template(..., base: SegmentTemplate | None = None)`: with `base`, the author edits that template (used by `widen_segment`) and must keep every setting it doesn't need to change.

- [x] **Step 1: Write the failing tests** (fake backends that write fixed JSON):
  - `test_each_turn_gets_a_fresh_workspace`: a stale card file planted in the workspace before a draft, repair or question turn is gone when the author runs.
  - `test_a_role_phrase_in_an_industry_is_refused`: a draft with an industry outside `INDUSTRIES` is repaired, then refused.
  - `test_the_author_never_receives_cards_or_detectors`: every message and file in the workspace is scanned for each approved card's id, statement text, condition text and `detector.sql` content; none appear (R86).
  - `test_planned_kinds_arrive_as_activity_words`: planning the structuring card puts "cash deposits" in the draft message.
  - `test_an_invalid_draft_is_repaired_then_refused`: a fake that always writes `Range(5, 1)` ends in `AppError` after 2 repairs.
  - `test_an_inexpressible_suggestion_is_marked_coming_later` (R85).
  - `test_answers_reach_the_redraft`.

- [x] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/segments/test_author.py -q`
Expected: FAIL

- [x] **Step 3: Implement** `author.py`, the three prompts (plain language; the vocabulary rendered from `SETTINGS` with labels and units; "you may only use these settings") and the jobs.

- [x] **Step 4: Run the tests**

Run: `uv run pytest tests/segments tests/app -q`
Expected: PASS

- [x] **Step 5: Commit** (`Draft customer segments with the segment author`)

### Task 8: App pages

**Files:**
- Modify: `src/redflag_sim/app/ui/pages/institution.py` (kind and lines of business), `src/redflag_sim/app/ui/pages/runs.py` (segment multiselect), `src/redflag_sim/app/ui/Home.py` (register the new page after "Your institution")
- Create: `src/redflag_sim/app/ui/pages/segments.py` ("Customer segments")
- Test: `tests/app/test_segments_pages.py` (AppTest)

**Interfaces:**
- Consumes: Task 6–7 service methods.
- Produces: the "Customer segments" page:
  1. Suggestions (with "Suggest segments" and "Describe your own"), "coming later" items with their reason.
  2. For a chosen segment: the plain summary, a sample month table and a 12-month bar chart (`segment_preview`), a control per setting (`adjust_segment`), "Ask me more" (`ask_more` / `answer_questions`), the red flags planned for this segment (multiselect of every card in the app, approved or not, by plain name, with a link to Add red flags for statements not yet added), and **Approve**.
  4. On the run form, a `NeedsWidening` offer is shown per segment with **Yes, add it** (`widen_segment`, then a link to review and approve the new version) and **No, leave it out of this segment** (sets `left_out`).
  3. Check results per segment in plain words, with the clash example and links to the card's page.

- [x] **Step 1: Write the failing AppTests:**
  - `test_the_page_shows_no_setting_keys_or_yaml` (labels only).
  - `test_approve_is_disabled_while_the_draft_has_problems`.
  - `test_a_clash_is_shown_with_its_example_and_a_card_link`.
  - `test_the_run_form_requires_a_segment_and_lists_only_approved_ones`.
  - `test_a_widening_offer_shows_yes_and_no_and_no_lets_the_run_start`.
  - `test_institution_kind_and_lines_are_saved`.

- [x] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/app/test_segments_pages.py -q`
Expected: FAIL

- [x] **Step 3: Implement the pages**, following `meaning.py` controls and `check.py` job progress (`st.fragment(run_every="3s")`).

- [x] **Step 4: Run the full suite and lint**

Run: `uv run pytest -q && uv run ruff check .`
Expected: all pass

- [x] **Step 5: Commit** (`Add the Customer segments page and segment choice on runs`)

### Task 9: Documentation

**Files:**
- Modify: `docs/architecture.md` (segments package, the one generation path, true profiles in the answer key, the drafting agent's isolation rule, R92a, the check keys), `docs/plans/2026-11-11-002-feat-red-flag-type-coverage-plan.md` (mark Units 4–5 superseded by this plan; Unit 6 stays), `docs/brainstorms/2026-11-10-red-flag-type-coverage-requirements.md` (note R57–R59 replaced by R83–R92), `AGENTS.md` (project structure: `segments/`)

- [x] **Step 1: Update the four documents.**
- [x] **Step 2: Tick this plan's tasks and set `status: completed`.**
- [x] **Step 3: Commit** (`Document customer segments`)

## User revision (2026-12-05)

The user chose the middle path for R92/R92a: planned red flags may be unapproved, and a run needing activity a segment lacks offers a new, approved segment version instead of refusing (Tasks 6–8).

## Review changes (2026-12-02, advisor GPT Astra 6.2)

1. Background and branch seeds no longer depend on `run_id` for segmented runs; R92a is tested across run IDs.
2. Slot profiles reach the sandbox as a pinned build input, bound one per customer, kept for replay.
3. A positive-replay contract (`normal_override.json`, kept rule names) and explicit replay failure kinds.
4. Fit works per condition with alternatives; multi-flag placement needs a shared segment; placements are balanced.
5. Profiles are drawn jointly (shares sum to 1, costs at most 85% of revenue, opening liquidity); the verifier is per account and per window.
6. Observable industries and occupations come from a controlled vocabulary; each author turn gets a fresh workspace.
7. Exact template versions on runs and resume; a successful check for the exact inputs gates every start, covering every approved detector.

## Requirements coverage

| Requirement | Task |
|---|---|
| R83 institution kind and lines (stored outside `Profile`; see the R83 amendment) | 6, 8 |
| R84 suggestions | 7, 8 |
| R85 only expressible segments | 1, 7 |
| R86 draft, review, ask me more; author isolation | 6, 7, 8 |
| R87 vocabulary, units, solvency | 1, 2 |
| R88 versions, pins, report | 4, 6 |
| R89 institution limits | 1, 2 |
| R90–R91 true profiles, verified activity | 2 |
| R91a episode customers | 4 |
| R92–R92a widening at approval; runs never change normal | 1, 3, 4, 7 |
| R93–R93a answer key; declared fields | 2, 4 |
| R94 runs pick segments; allocation | 4, 6, 8 |
| R94a built-in segments | 3, 6 |
| R95 interventions on profiles (relative parameters out of scope) | 4 |
| R96 checks, clashes block pairings | 5, 6 |
| R96a institution changes | 6 |
| R97 reproducibility | 2, 3, 4 |
