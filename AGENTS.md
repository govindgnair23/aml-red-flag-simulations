# Repository Guidelines

## Project Purpose
Build a four-agent AML simulation pipeline that turns natural-language red flags into validated synthetic transactions:

1. `Specifier` defines what to simulate (contract schema)
2. `Seeder` defines how to simulate (distributions/topology)
3. `Simulator` generates data through deterministic tools
4. `Verifier` validates outputs and drives iteration feedback

## Source of Truth Documents
Use these docs as canonical, in this order:

1. `PLANS.md` (ExecutionPlan standard and required structure)
2. `docs/agentic_system_design.md` (overall architecture, responsibilities, contracts)
3. `docs/implementation_plan.md` (framework and delivery sequence)
4. `docs/red_flag_*_agent.md` (agent-specific behavior and prompts)
5. `docs/red_flag_data_model.md`, `docs/simulation_techniques.md`, `docs/simulation_ontology.md` (domain references)

If docs conflict, align new work to (1), then (2) and (3), then patch the conflicting doc.

## Execution Plans (Required)
Execution planning must follow `PLANS.md` exactly.

- Before implementation of any non-trivial change, create or update an ExecutionPlan in `plans/` (one plan file per major phase).
- Treat each phase from `docs/implementation_plan.md` as its own ExecutionPlan scope:
  - Phase 1: Foundation
  - Phase 2: Tools
  - Phase 3: Agents
  - Phase 4: Workflow
  - Phase 5: Testing
- Each phase plan must be self-contained for a novice and include all required living sections from `PLANS.md`:
  - `Progress`
  - `Surprises & Discoveries`
  - `Decision Log`
  - `Outcomes & Retrospective`
- Update the active phase plan continuously while working; do not leave plan state stale at stopping points.
- Include exact commands, expected observable outcomes, and acceptance behavior in every phase plan.

## Current Architecture Decisions
- Framework: LangChain Deep Agents + LangGraph orchestration
- Communication: file-based handoff in `runtime/contracts/{run_id}/`
- Iteration loop: `Verifier -> Seeder -> Simulator -> Verifier` until pass or max iterations
- Simulator generation: full regeneration each iteration (no incremental patching)
- Reproducibility: RNG seed derived from seeded contract hash
- Verifier: hybrid approach (LLM for assertion parsing/feedback language, deterministic metric calculations)

## Known Doc Drift to Watch
- Some agent docs still say "two-agent pipeline"; implementation target is the four-agent pipeline.
- Some examples mention Claude SDK tools directly; implementation plan standardizes on Deep Agents/LangGraph.
- Wikilink-style references are acceptable in docs, but runnable code should use standard Python imports/paths.

## Project Structure
Current repo is docs-centric. Code should follow:

- `src/agents/` agent wrappers and prompts integration
- `src/tools/` deterministic generation/validation/file I/O tools
- `src/workflow/` LangGraph state machine
- `src/ontology/` executable constraints
- `tests/` mirrored by module area (`tests/tools`, `tests/agents`, `tests/workflow`)
- `runtime/contracts/` run artifacts (must be gitignored)

## Build, Test, and Development Commands
Baseline docs commands:

- `ls docs/`
- `rg -n "TODO|FIXME|Open|Decided" docs/`
- `markdownlint docs/**/*.md` (if installed)

When Python code exists, standardize on:

- `uv run pytest`
- `uv run ruff check .`

## Coding and Naming Conventions
Markdown:

- Sentence-case headings
- Bullet lists for requirements; numbered lists for workflows
- Keep files snake_case and descriptive

Python:

- 4-space indentation
- Type hints on public functions
- `snake_case` functions/files, `PascalCase` classes, `UPPER_SNAKE_CASE` constants
- Keep tools deterministic and side-effect scoped

## Testing Expectations
When adding executable code:

- Use `pytest`
- Test naming: `test_<behavior>.py`
- Cover happy path, failure path, and boundary conditions
- Add reproducibility tests for seed-driven generation
- Add one end-to-end workflow test for the prototype red flag

## Contribution and PR Guidance
- Use imperative commit subjects (example: `Add verifier satisfiability checks`)
- Keep docs-only and code refactors separate unless tightly coupled
- In PR description include:
  - purpose
  - changed files
  - validation commands run
  - before/after behavior examples for spec or agent changes

## Security and Config
- Never commit secrets, keys, or `.env` files
- Commit only safe templates like `.env.example`
- Treat `runtime/` outputs as non-source artifacts unless explicitly needed for fixtures
