# Repository Guidelines

## Project purpose

Synthesize labeled **episodes** of transactions that verifiably contain known AML red flags (for example, from FinCEN alerts and advisories) so that:

1. An institution can run the episodes through its transaction monitoring system (TMS) and measure **recall** per red flag.
2. An AI investigator can be scored on naming which red flags (out of a candidate list) each episode contains.

Downstream systems see only the observable CSVs. The answer key is kept separately and never shared with the system under test.

## Source of truth

Use these, in this order:

1. `docs/architecture.md`: canonical architecture, contracts, isolation rules
2. `docs/brainstorms/*-requirements.md`: requirements (R-numbers) and rationale
3. `docs/plans/*-plan.md`: active implementation plans
4. `docs/solutions/`: institutional learnings captured with `/ce:compound`

`docs/archive/` holds the superseded four-agent design (Specifier/Seeder/Simulator/Verifier) and its ExecPlans; `archive/legacy/` holds that design's code and tests. Both are historical: don't implement from it, and don't update it. If an active doc conflicts with the archive, the active doc wins.

## Workflow (compound engineering)

This project uses the compound-engineering skills:

1. `/ce:brainstorm` → requirements in `docs/brainstorms/YYYY-MM-DD-<topic>-requirements.md`
2. `/ce:plan` → plans in `docs/plans/YYYY-MM-DD-NNN-<type>-<name>-plan.md`
3. `/ce:work` → execute a plan; tick its unit checkboxes as units land
4. `/ce:review` → review before opening a PR
5. `/ce:compound` → record non-obvious solutions in `docs/solutions/<category>/`

Rules:

- Non-trivial changes start from a plan in `docs/plans/`. Keep the plan's checkboxes and `status` current.
- When a change alters architecture or contracts, update `docs/architecture.md` in the same PR.
- Use `/ce:compound` after resolving anything surprising: sandbox issues, detector failure modes, model behavior, invariant edge cases.

## Architecture decisions (summary)

- **Two stages.** Stage A is once per red flag: card → examples → detector → human sign-off. Stage B is per run: generator agent → episode scripts → all detectors → CSV + answer key.
- **Red flag cards** (`cards/<flag_id>/card.yaml`) hold approved conditions, required fields and variation dimensions. Cards and detectors are versioned and frozen once approved.
- **Frontier models write the detectors and episode scripts.** There is no pattern-tool library and no tool-catalog search.
- **Detectors** default to DuckDB SQL over `customers`/`accounts`/`transactions`. Use Python with networkx only for time-ordered graph patterns. Detectors return `Hit`s with evidence IDs.
- **World core** (deterministic) enforces: balances, money arriving before it leaves, valid codes, amounts rounded to cents, realistic timestamps, IDs that reveal nothing, the CSV layout, and evidence kept out of observable output.
- **Isolation:**
  - Detector authors see only the card.
  - Example authors never see detector code.
  - The generator sees detector results, never detector code.
- **Reproducibility:** an episode is its script plus a seed (`seeding.derive_effective_seed`).
- **Approval happens only in the app.** A person approves a card's meaning and behavior in the local app (`redflag-sim app`). The app's state machine owns card status (the YAML `status:` line mirrors it); never set `approved` by editing YAML. Stage B must use `app.service.list_approved_cards()`, which re-checks the detector hash.
- **Model-written code runs under the macOS Seatbelt sandbox** (`REDFLAG_SIM_SANDBOX=seatbelt`, the default on macOS; it fails closed). `guard` is a developer opt-in for our own prompts only, and is refused for user-supplied input.
- **Agent harness:** LangChain Deep Agents, model-agnostic. `REDFLAG_SIM_MODEL` is a LangChain `provider:model` string (default `openai:gpt-6.1-sol`; e.g. `anthropic:<model>`, `google_genai:<model>` with `--extra google`, `ollama:<model>` with `--extra ollama`), with keys in the provider's usual environment variable. An opt-in Codex CLI backend (`REDFLAG_SIM_BACKEND=codex` or `--backend codex`) runs OpenAI models through a local `codex login` under a Codex OS sandbox. There is no multi-agent LangGraph pipeline.

## Project structure

- `src/redflag_sim/`: package
  - `seeding.py`: seed derivation
  - `world/`: world core, transaction codes, CSV export
  - `cards/`: card schema and loader
  - `sandbox/`: subprocess runner for model-written code
  - `detect/`: detector runner and `Hit`
  - `stage_a/`, `stage_b/`: agent wrappers, prompts, pipelines (Stage A: examples, detector, variant sweep and oracle, checks, scenarios and edge questions)
  - `intake/`: pasted text or PDF → red flag statements → triage and draft cards (AI card author)
  - `segments/`: customer segments: fixed vocabulary, templates, true profiles, activity, verification, fit, checks against approved detectors, the drafting agent and built-in segments
  - `app/`: the local app: SQLite store, card state machine, jobs and worker, service layer, launcher, keys, estimates, evidence pack; `app/ui/` holds the Streamlit pages
- `cards/<flag_id>/`: `card.yaml`, `examples/`, `detector.sql|py`, `review.md`
- `tests/`: mirrors the package (`tests/world`, `tests/detect`, ...)
- `runtime/`: run outputs (gitignored)
- `docs/`: see Source of truth

Some of this layout is still being built (see the active plan). The old code lives in `archive/legacy/`, which is excluded from pytest and ruff.

## Commands

- `uv sync`: install (always use `uv` for dependencies; never use pip directly)
- `uv run pytest`: tests
- `uv run ruff check .`: lint
- `uv run redflag-sim app`: start the local app (the user-facing way to draft, check and approve cards)
- `uv run redflag-sim stage-a cards/<flag_id>`: Stage A for one card (developer CLI; live model calls)
- `uv run redflag-sim intake <file.pdf|file.txt>`: draft cards from a document (developer CLI; live model calls)
- `uv run redflag-sim run <spec.json>`: a Stage B run from a run spec, under the app's guards (developer CLI; live model calls)

## Coding conventions

Python:

- 4-space indentation, type hints on public functions
- `snake_case` functions/files, `PascalCase` classes, `UPPER_SNAKE_CASE` constants
- World core, detector runner, export and scoring must be deterministic and free of side effects outside their output directory
- Never let a red flag name, role or evidence tag reach an observable column or ID

Markdown:

- Sentence-case headings; bullets for requirements, numbered lists for workflows
- snake_case or the dated kebab-case names that the ce skills use

## Testing

- `pytest`, files named `test_<behavior>.py`
- Cover the happy path, failure paths and boundaries; world invariants are written test-first
- Reproducibility tests for anything seeded (same seed gives identical output)
- Agent tests run offline with fake models and assert what each agent *receives* (isolation), not model quality
- Live model runs are opt-in and never part of the default `uv run pytest`

## Commits and PRs

- Imperative commit subjects (e.g. `Add world core balance invariants`)
- Keep docs-only changes and code changes in separate commits unless they are tightly coupled
- PR description: purpose, the plan/units it covers, changed files, validation commands run

## Security and config

- Never commit secrets, keys or `.env` files; commit only `.env.example`
- Model-written code runs only through the sandbox runner, never via `exec` in-process
- `runtime/` outputs are non-source artifacts unless explicitly promoted to fixtures
