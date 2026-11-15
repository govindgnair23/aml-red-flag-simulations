---
title: "feat: Institution profile (offered types, hard limits per customer type, teller hours)"
type: feat
status: completed
date: 2026-11-15
origin: docs/brainstorms/2026-11-15-institution-profile-requirements.md
---

# Institution profile Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One institution-wide profile, set first in the local app, that every world build obeys: which standard transaction types are offered, hard limits per customer type, and teller hours.

**Architecture:** A pure `redflag_sim.world.institution` module holds the `Profile` and the one breach check. The trusted sandbox drivers load the profile from a read-only input before the model-written script runs, so `World()` enforces it without the script passing anything. The parent then re-checks the exported CSVs with the same check. The app stores the profile as `institution.yaml` in its workspace, versions it, and points the worker at it.

**Tech Stack:** Python 3.13, PyYAML (already a dependency), Streamlit, SQLite store, macOS Seatbelt sandbox, pytest, `uv`.

**Spec:** `docs/brainstorms/2026-11-15-institution-profile-requirements.md` (R67–R82).

## Global Constraints

- Use `uv` for everything (`uv run pytest`, `uv run ruff check .`); never pip.
- Defaults (R69): `ATM_WITHDRAWAL` $1,000/day individual and business; `CARD_PURCHASE` $5,000/day individual, $10,000/day business; `P2P_OUT` $2,500/day individual, $10,000/day business; no per-transaction caps; every other type uncapped; all 15 types offered.
- Teller hours default (R70): Monday–Saturday, 08:00–18:00, `[open, close)`.
- Limits are per account; a daily limit is the sum over the posting's calendar date (`ts.date()`, naive local time).
- Customer types are exactly `individual` and `business`.
- The profile never reaches a detector author, a detector's sandbox, a card or an observable CSV.
- World core, export and the breach check stay deterministic: same seed + script + profile → byte-identical output.
- Every breach message starts with `INSTITUTION_ERROR_PREFIX = "institution profile: "` so callers can recognise it.
- With no profile supplied, `World` uses `Profile.default()`: plan 2026-11-15-001's $1,000 ATM rule and branch hours are unchanged, and the defaults add the CARD_PURCHASE and P2P_OUT daily limits (R69).
- `ALWAYS_OFFERED` (PAYROLL, BILL_PAY, CARD_PURCHASE, ACH_CREDIT, ACH_DEBIT) can't be switched off in v1 (advisor item 3).

## Review Focus

1. **A hand-edited or corrupt `institution.yaml`.** Expect a clear `ProfileError` naming the field, shown on the Institution page; builds fail closed rather than falling back to defaults. Test in Task 1.
2. **Profile saved while a job runs.** Expect the save to be refused ("wait for the running check to finish"), so one check never mixes two profiles. Test in Task 7.
3. **A script that bypasses the in-world check** (builds `World` with its own profile or monkeypatches). Expect the parent re-check to fail the build anyway. Test in Task 4.
4. **The approved funnel card's positive with `outflow_channel = ATM_WITHDRAWAL`** (one large withdrawal). Expect the probe to report an institution breach and resample, not raise `FeasibilityError`. Test in Task 4.
5. **A customer type other than the two** (`add_customer(type="trust")`). Expect `WorldInvariantError` at `add_customer`, not a silent "no limits". Test in Task 2.

## Advisor review (2026-11-15)

The plan was reviewed by the Fable Advisor session at 51ac1fc (9 material, 9 minor findings). It confirmed that no profile value reaches detector authors or detectors, and that the parent re-check is the real enforcement (a script can import `redflag_sim.world.core` and switch the profile). Each finding and what was done:

**Material**

1. *Import cycle and import guard* (Tasks 1, 4). **Accepted.** The module is `redflag_sim/world/institution.py`; `CENT`/`to_cents` move to `world/money.py` (re-exported from `core`). Drivers call one function, `world.core.use_institution_file("inputs/institution.json")`, which the import guard allows.
2. *The background filter can't run where planned* (Task 3). **Accepted.** `make_posting(..., enforce_institution=True)`; `RuleContext.enforce_institution` is `False` for normal-model contexts, and `generate_postings` filters those postings.
3. *Dropping background credits breaks builds; rules hard-code teller days and hours* (Task 3). **Accepted, with a ruling:** `ALWAYS_OFFERED = {PAYROLL, BILL_PAY, CARD_PURCHASE, ACH_CREDIT, ACH_DEBIT}` can't be switched off in v1 (`ProfileError` names the type; the page shows them as always offered). This narrows R67; substitution is deferred. `RuleContext.business_days()` uses the profile's teller days, and the teller-cash rules clamp their times to the teller hours (`ctx.teller_time`), so the default profile gives byte-identical draws. Manual `world.post` postings and intervention postings count toward the running daily sums before background postings.
4. *Trusted in-process background worlds ignore the profile* (`stage_a/tools.py`, added to Task 4). **Accepted.** `background_world(s)` build `World(..., institution=active_profile())`; `ensure_background` rebuilds when the cached world's profile hash (`.institution.sha256`) differs.
5. *Breaching defaults still raise `FeasibilityError`* (Task 4). **Accepted.** `flag_profile` and `probe_flag`'s last fallback try `{}` and then one candidate per offered value of each code-valued categorical dimension (`institution_cards.fallback_settings`); `FeasibilityError` is raised only when none builds. Tested with an ATM-only default under a profile without ATM.
6. *"Skipped" rests on a string the script controls* (Task 5). **Accepted.** The parent decides: `institution_cards.variant_forbidden(card, profile, settings)` (a setting names a switched-off code, or an amount over that code's per-transaction limit, or over its daily limit for every customer type). Only those variants are `not_buildable` (a new status; `skipped` keeps its meaning). Any other institution error from a run is an `example_failure`. A linked threshold left with no judged variant makes the sweep fail (`SweepResult.uncovered`), reported in `review.md`.
7. *Skipped variants become untested ground after a profile change* (Tasks 5–7). **Accepted.** The Stage A summary records the profile sha256 and the not-buildable variants' settings; approval records the profile sha256. `Service.recheck_advised(card_id)` returns a plain reason when the current profile makes a previously not-buildable variant buildable; the card page shows "re-run the check". The card is not reopened (R79).
8. *The allocator isn't profile-aware* (`stage_b/allocate.py`, added to Task 6). **Accepted.** `allocate(spec, profiles, institution=None)` drops switched-off codes from categorical dimensions before stratifying and adds a `not_offered` relaxation per flag ("not available at this institution").
9. *Two ways to resolve the profile* (Tasks 4, 7). **Accepted.** One resolver, `institution_runtime.active_profile()`: the `REDFLAG_SIM_INSTITUTION` path if set, else the app home's `workspace/institution.yaml` if it exists, else the default. App jobs snapshot the profile once at job start (`<run dir>/institution.yaml`) and point the env var at the snapshot for the job, so a save during a claimed job can't mix profiles.

**Minor**

10. *`answer/institution.json` is forgeable inside the sandbox.* **Accepted.** After `recheck`, the parent overwrites it with the full profile (`to_dict()`), version and sha256.
11. *A version alone doesn't reproduce an episode.* **Accepted** via item 10: each build stores the full profile.
12. *`recheck` must fail on unknown customer types, orphan accounts, unknown codes.* **Accepted**, tested in Task 4.
13. *Validate pairs; limits on off types; whole hours.* **Accepted:** `INTERNAL_TRANSFER_IN`/`OUT` must be on or off together; limits on a switched-off type are dropped by `to_dict` (ignored); whole hours are intended.
14. *Messages must say how to stay within the limit.* **Accepted:** daily-limit messages keep "spread them over more days or use another channel", asserted in tests.
15. *"Current behaviour unchanged" isn't quite true.* **Accepted:** the Global Constraint now says the default profile adds the CARD_PURCHASE and P2P_OUT limits; the repo cards' examples are run under the defaults in Task 4.
16. *Only `start_stage_a` is blocked.* **Accepted:** a note in the Stage B plan for its run entry point (Task 8).
17. *Test isolation; Codex env.* **Accepted:** an autouse fixture in `tests/conftest.py` clears the env var and resets `use_institution`. The Codex backend inherits the parent environment for its tool commands (checked in Task 4).
18. *`measured_codes` pulls Stage B into the app; range-warning wording.* **Accepted:** `measured_codes` moves to `cards/scope.py` (re-exported from `stage_b.allocate`); the Meaning-page warning says episodes will avoid those values, and never suggests narrowing the card.

*Over-built:* `World(institution=...)` stays, documented as for trusted callers and tests; scripts get the profile only through the drivers.

---

### Task 1: The profile module

**Files:**
- Create: `src/redflag_sim/world/institution.py`, `src/redflag_sim/world/money.py` (`CENT`, `to_cents`, moved out of `core.py` and re-exported there)
- Test: `tests/world/test_institution.py`

**Interfaces:**
- Produces:
  - `CUSTOMER_TYPES = ("individual", "business")`, `INSTITUTION_ERROR_PREFIX`.
  - `class ProfileError(ValueError)`.
  - `@dataclass(frozen=True) class Limit: daily: Decimal | None = None; per_transaction: Decimal | None = None`.
  - `@dataclass(frozen=True) class Profile: version: int; offered: frozenset[str]; limits: Mapping[tuple[str, str], Limit]` (key `(code, customer_type)`); `teller_days: frozenset[int]` (Mon=0); `teller_open: int; teller_close: int` (hours).
  - `Profile.default() -> Profile`, `Profile.from_dict(d) -> Profile`, `Profile.to_dict() -> dict`, `Profile.sha256() -> str` (over canonical JSON of `to_dict()` minus `version`), `Profile.limit(code, customer_type) -> Limit`.
  - `load_profile(path: Path) -> Profile`, `save_profile(profile: Profile, path: Path) -> None` (YAML).
  - `posting_problem(profile, code, amount: Decimal, ts: datetime, customer_type, *, branch_channel: bool) -> str | None`: not offered, over per-transaction limit, teller cash outside hours.
  - `daily_problems(profile, postings: Iterable[tuple[str, str, str, Decimal, date]]) -> list[str]`: tuples are `(account_id, customer_type, code, amount, day)`, in time order; one message per account/day/code that goes over.
  - `PLAIN_NAMES: dict[str, str]` (e.g. `"ATM_WITHDRAWAL": "ATM withdrawal"`, `"P2P_OUT": "Person-to-person transfer out"`), and `prompt_text(profile) -> str` (offered types, limits per customer type, teller hours, as Markdown bullets).

- [x] **Step 1: Write the failing tests**

```python
def test_defaults_match_the_spec():
    p = Profile.default()
    assert p.offered == frozenset(CODES)
    assert p.limit("ATM_WITHDRAWAL", "individual") == Limit(daily=Decimal("1000"))
    assert p.limit("ATM_WITHDRAWAL", "business") == Limit(daily=Decimal("1000"))
    assert p.limit("CARD_PURCHASE", "business").daily == Decimal("10000")
    assert p.limit("P2P_OUT", "individual").daily == Decimal("2500")
    assert p.limit("WIRE_OUT", "business") == Limit()
    assert (p.teller_days, p.teller_open, p.teller_close) == (frozenset(range(6)), 8, 18)

def test_round_trip_and_hash_ignore_version(tmp_path): ...  # save → load equal; sha256 equal across versions, differs when a limit changes

@pytest.mark.parametrize("bad, field", [
    ({"offered": ["NOT_A_CODE"]}, "NOT_A_CODE"),
    ({"limits": {"ATM_WITHDRAWAL": {"trust": {"daily": 5}}}}, "trust"),
    ({"limits": {"ATM_WITHDRAWAL": {"individual": {"daily": -1}}}}, "daily"),
    ({"teller_hours": {"open": 18, "close": 8}}, "teller"),
])
def test_bad_profiles_raise_profile_error_naming_the_field(bad, field): ...

def test_posting_problem_cases():  # not offered; 1000.01 over a 1000 per-transaction cap; teller cash Sunday / 18:00; all messages start with the prefix

def test_daily_problems_sum_per_account_day_and_code():  # 600 + 400 ok, + 0.01 breaches; other account or next day ok; business uses business limit
```

- [x] **Step 2: Run** `uv run pytest tests/world/test_institution.py -q`. Expected: FAIL (module missing).
- [x] **Step 3: Implement** `institution.py`. YAML shape: `version`, `offered: [codes]`, `limits: {code: {customer_type: {daily, per_transaction}}}`, `teller_hours: {days: [Mon..Sat names], open, close}`. Amounts become `Decimal` via `world.money.to_cents`. Import only `world.codes` and `world.money`, never `world.core` (core imports this module).
- [x] **Step 4: Run** the tests. Expected: PASS.
- [x] **Step 5: Commit** `Add the institution profile module`.

### Task 2: The world enforces the profile

**Files:**
- Modify: `src/redflag_sim/world/core.py` (remove `ATM_DAILY_LIMIT`, `_check_atm_limit`, `BRANCH_OPEN_HOUR`/`BRANCH_CLOSE_HOUR` use; `__init__`, `add_customer`, `make_posting`, `build`)
- Modify: `src/redflag_sim/world/export.py` (write `answer/institution.json`)
- Test: `tests/world/test_world_invariants.py`, `tests/world/test_export.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `World(seed, branch_seed=None, institution: Profile | None = None)`; `world.institution` (the resolved profile).
  - `use_institution(profile: Profile | None) -> None` in `world/core.py`: sets the module-level profile that `World()` uses when `institution` is None (the drivers call it; `None` resets to the default).
  - Export writes `answer/institution.json` = `{"version": ..., "sha256": ...}`.

- [x] **Step 1: Write the failing tests.** Keep the three ATM tests from plan 2026-11-15-001 (now driven by the default profile; match `"institution profile: "`). Add:
  - `test_type_not_offered_is_rejected_at_post` (profile without `WIRE_OUT`).
  - `test_per_transaction_limit_rejected_at_post`.
  - `test_business_customer_uses_business_daily_limit` (CARD_PURCHASE 9,000 on one day: business ok, individual raises).
  - `test_teller_hours_come_from_the_profile` (profile with close 20: 19:00 deposit ok).
  - `test_unknown_customer_type_rejected` (`add_customer(type="trust")` raises `WorldInvariantError`).
  - `test_use_institution_applies_to_new_worlds_and_resets`.
  - In `test_export.py`: `answer/institution.json` holds the default version and hash; nothing about the profile appears in `observable/`.
- [x] **Step 2: Run** `uv run pytest tests/world -q`. Expected: the new tests FAIL.
- [x] **Step 3: Implement.** `make_posting` calls `posting_problem` with the account owner's type; `build()` calls `daily_problems` over the sorted ledger before the balance pass; both raise `WorldInvariantError` with the message as is.
- [x] **Step 4: Run** `uv run pytest tests/world tests/stage_b -q`. Expected: PASS.
- [x] **Step 5: Commit** `Enforce the institution profile in the world core`.

### Task 3: Background activity obeys the profile

**Files:**
- Modify: `src/redflag_sim/world/interventions.py` (`generate_postings`)
- Test: `tests/world/test_normal_model.py`

**Interfaces:**
- Consumes: `world.institution`, `posting_problem`, limits from Task 1.
- Produces: no new names. Normal-model postings that would breach the profile are dropped; intervention postings are never dropped (they fail loudly in `build()`).

- [x] **Step 1: Write the failing tests.**
  - `test_normal_model_skips_types_not_offered` (profile without `ATM_WITHDRAWAL`: no ATM rows, build succeeds).
  - `test_normal_model_stays_within_daily_limits` (ATM daily 100: build succeeds, every account/day ATM sum ≤ 100).
  - `test_normal_model_under_a_profile_is_deterministic` (two builds byte-identical).
  - `test_intervention_breach_is_not_dropped` (intervention posting over the limit → `WorldInvariantError`).
- [x] **Step 2: Run** them. Expected: FAIL.
- [x] **Step 3: Implement.** Filter normal-model postings in `(ts, key)` order: drop a posting when `posting_problem` is not None or when adding it would take its account/day/code sum over the daily limit. Intervention postings count toward the running sums first, so background activity yields to the planted pattern.
- [x] **Step 4: Run** `uv run pytest tests/world -q`. Expected: PASS.
- [x] **Step 5: Commit** `Keep normal-model activity within the institution profile`.

### Task 4: The sandbox supplies the profile, the parent re-checks

**Files:**
- Create: `src/redflag_sim/institution_runtime.py`
- Modify: `src/redflag_sim/stage_a/_example_driver.py`, `src/redflag_sim/stage_b/_episode_driver.py`, `src/redflag_sim/stage_a/examples.py` (`run_example`), `src/redflag_sim/stage_b/episode.py` (`run_build`), `src/redflag_sim/stage_a/tools.py` (background worlds, advisor item 4), `src/redflag_sim/stage_b/feasibility.py` (fallback settings, item 5)
- Test: `tests/test_institution_runtime.py`, `tests/stage_b/test_feasibility.py`

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces:
  - `INSTITUTION_ENV = "REDFLAG_SIM_INSTITUTION"` and `active_profile() -> Profile`: loads the YAML at that path if set (a `ProfileError` propagates), else `Profile.default()`.
  - `sandbox_inputs(profile: Profile, tmp_dir: Path) -> dict[str, Path]`: writes `institution.json` and returns `{"institution.json": path}` for `run_script(inputs=...)`.
  - `recheck(world_dir: Path, profile: Profile) -> list[str]`: reads the exported `customers`, `accounts` and `transactions` CSVs, and runs `posting_problem` and `daily_problems`.
  - Drivers: before importing the script, `use_institution(Profile.from_dict(json.load("inputs/institution.json")))` when the file exists.
  - `run_example(...)` and `run_build(...)` gain `profile: Profile | None = None` (default `active_profile()`). A non-empty `recheck` turns the run into a failure whose error is the first message. The detector runner is not touched.

- [x] **Step 1: Write the failing tests.**
  - `test_active_profile_reads_the_env_path_and_defaults_without_it` (monkeypatch env).
  - `test_script_world_obeys_the_supplied_profile` (fixture script posts 2 × $600 ATM on one day; under the default the run fails with the prefix; under a $2,000 profile it builds).
  - `test_parent_recheck_catches_a_script_that_bypasses_the_profile` (script calls `use_institution` with a permissive profile, then posts $3,000 ATM; run fails with the prefix).
  - `test_detector_sandbox_gets_no_profile` (`run_detector` inputs never include `institution.json`).
  - In `test_feasibility.py`: `test_positive_probe_reports_an_institution_breach` (funnel positive with `outflow_channel: "ATM_WITHDRAWAL"` → `ok` false, the problem contains `"institution profile: "`, no exception).
- [x] **Step 2: Run** `uv run pytest tests/test_institution_runtime.py tests/stage_b/test_feasibility.py -q`. Expected: FAIL.
- [x] **Step 3: Implement** as in Interfaces.
- [x] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [x] **Step 5: Commit** `Supply the institution profile to sandboxed builds and re-check exports`.

### Task 5: Prompts show the profile; Stage A skips variants it forbids

**Files:**
- Modify: `src/redflag_sim/stage_a/prompts/world_api.md` (replace the hard-coded teller-hours and ATM lines with `{institution}`), `src/redflag_sim/stage_a/authors.py` (fill `{institution}` for the example author), `src/redflag_sim/stage_b/generator.py` (`system_prompt` fills it), `src/redflag_sim/stage_a/sweep.py`, `src/redflag_sim/stage_a/review.py`
- Test: `tests/stage_a/test_authors.py` (or the existing isolation test file), `tests/stage_b/test_generator.py`, `tests/stage_a/test_sweep.py`

**Interfaces:**
- Consumes: `prompt_text(active_profile())`, `INSTITUTION_ERROR_PREFIX`.
- Produces: `VariantRun.skipped -> bool` (the run failed with an institution breach). Skipped variants are excluded from the three-party agreement and listed in `review.md` under "Not buildable at this institution".

- [x] **Step 1: Write the failing tests.**
  - The example author's and the generator's system prompts contain `prompt_text(profile)` for a non-default profile, and no `{institution}` placeholder remains.
  - The detector author's prompt contains none of the `prompt_text` lines (isolation).
  - A sweep with one variant whose build fails with the prefix: `judge` doesn't count it as a failure, and `review.md` lists it.
  - The golden prompt fixture `tests/fixtures/playbooks/legacy_messages.json` is regenerated only if it embeds `world_api.md`; check this with a diff before regenerating.
- [x] **Step 2: Run** them. Expected: FAIL.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `uv run pytest tests/stage_a tests/stage_b -q`. Expected: PASS.
- [x] **Step 5: Commit** `Show the institution profile to authors and skip variants it forbids`.

### Task 6: Cards the institution can't run, and range warnings

**Files:**
- Create: `src/redflag_sim/institution_cards.py`
- Modify: `src/redflag_sim/app/service.py` (`list_approved_cards`, plus a new `Service.unrunnable_cards()`), `src/redflag_sim/stage_b/allocate.py` (switched-off categorical values, item 8), `src/redflag_sim/cards/scope.py` (`measured_codes`, item 18)
- Test: `tests/test_institution_cards.py`, `tests/app/test_service.py` (or the nearest existing service test)

**Interfaces:**
- Consumes: `Card`, `Card.measure_for`, condition `scope`, Task 1.
- Produces:
  - `unrunnable(card: Card, profile: Profile) -> list[str]`: one plain reason per condition when every code it can count (scope codes, else its linked dimensions' measure codes or direction, as in `stage_b.allocate.measured_codes`) is not offered.
  - `range_conflicts(card: Card, profile: Profile) -> list[str]`: per amount dimension with a single code, warns when the range's top is over that code's per-transaction limit, or over its daily limit for every customer type.
  - `list_approved_cards()` leaves out cards where `unrunnable` is non-empty. `Service.unrunnable_cards() -> dict[str, list[str]]` returns them for the UI.
- [x] **Step 1: Write the failing tests.** The funnel card with `WIRE_OUT`, `CASH_WITHDRAWAL`, `ATM_WITHDRAWAL` and `P2P_OUT` all off is unrunnable (the reason names c4); with only `WIRE_OUT` off, it's runnable. The structuring card with `CASH_DEPOSIT` off is unrunnable. A card whose amount range tops out at $1,500 on `ATM_WITHDRAWAL` gets a range warning. `list_approved_cards` drops an unrunnable approved card.
- [x] **Step 2: Run** them. Expected: FAIL.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `uv run pytest tests/test_institution_cards.py tests/app -q`. Expected: PASS.
- [x] **Step 5: Commit** `Flag cards the institution can't run`.

### Task 7: The app: Institution page first, versioned saves

**Files:**
- Modify: `src/redflag_sim/app/store.py` (`AppPaths.institution` = `home / "workspace" / "institution.yaml"`), `src/redflag_sim/app/service.py`, `src/redflag_sim/app/worker.py` (set `REDFLAG_SIM_INSTITUTION` to `AppPaths.institution` at start), `src/redflag_sim/app/ui/Home.py` (Institution page first in navigation), `src/redflag_sim/app/ui/pages/home.py` (step 1)
- Create: `src/redflag_sim/app/ui/pages/institution.py`
- Test: `tests/app/test_institution_service.py`

**Interfaces:**
- Consumes: Tasks 1 and 6.
- Produces (on `Service`):
  - `institution() -> Profile` (the saved one, or the default if none is saved).
  - `institution_confirmed() -> bool` (settings key `institution_confirmed`).
  - `save_institution(session, profile) -> int`: writes the YAML with `version + 1` and audits `card_id="institution"`, `event="institution_saved"` with the old and new `to_dict()`. Raises `NotAllowed` while any job is queued or running, and when the profile is unchanged. Returns the new version.
  - `confirm_institution(session) -> None`: saves the defaults if nothing is saved, then sets the flag.
  - `institution_change_effects(profile) -> dict[str, list[str]]`: approved cards that would become unrunnable, with reasons (R82).
  - `start_stage_a` raises `NotAllowed("Set up the institution first.")` until confirmed.
- [x] **Step 1: Write the failing tests:**
  - `save_institution` bumps the version, writes the YAML and audits old and new values.
  - A save is refused while a job runs, and refused when nothing changed.
  - `start_stage_a` is blocked until confirmed, and works after `confirm_institution`.
  - `institution_change_effects` lists the funnel card when every one of its outflow types is switched off.
  - A corrupt YAML makes `institution()` raise `ProfileError`, which the page shows as an error.
  - The worker environment points at `AppPaths.institution`.
- [x] **Step 2: Run** `uv run pytest tests/app/test_institution_service.py -q`. Expected: FAIL.
- [x] **Step 3: Implement the service, then the page.** The page has:
  - an "offered" switch per type, using its `PLAIN_NAMES` label;
  - an editable table of types × {individual, business} × {per day, per transaction} in dollars, where blank means no cap;
  - teller days and hours;
  - before saving, any cards the change affects (`institution_change_effects`);
  - a "Use these settings" button that confirms.

  Home shows "Step 1: set up your institution" until it is confirmed. The Meaning page (`pages/meaning.py`) shows `range_conflicts(card, institution())` as a warning under the variation ranges.
- [x] **Step 4: Run** `uv run pytest tests/app -q`. Then launch `uv run redflag-sim app`, and on the Institution page change the P2P limit, save, and see the version go up. Expected: PASS, and the page works. *(2026-11-15: the tests pass, including Streamlit AppTest runs of the page that change the P2P limit and see version 1 saved; the manual launch was not done.)*
- [x] **Step 5: Commit** `Add the Institution page and versioned profile saves`.

### Task 8: Documentation

**Files:**
- Modify: `docs/architecture.md`:
  - World core invariants: the profile replaces the fixed ATM limit and branch hours.
  - Isolation: the profile never goes to detector authors or detectors.
  - Reproducibility: an episode is its script, seed and profile version.
  - The app's first step.
- Modify: this plan (tick the units, set `status: completed`), and `docs/plans/2026-11-15-001-fix-world-realism-plan.md` (note that the profile superseded `ATM_DAILY_LIMIT`).
- Modify: `docs/plans/2026-11-11-001-feat-stage-b-episode-generator-plan.md`: add a note for Units 5–8 that the run record stores the profile version and sha256, and uses `list_approved_cards()`, which already leaves out unrunnable cards.

- [x] **Step 1: Edit** the docs.
- [x] **Step 2: Run** `uv run pytest -q && uv run ruff check .`. Expected: all pass, and lint is clean.
- [x] **Step 3: Commit** `Document the institution profile`. This is a docs-only commit.
