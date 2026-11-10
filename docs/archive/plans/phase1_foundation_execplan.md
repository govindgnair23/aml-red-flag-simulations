# Phase 1 Foundation ExecPlan: Bootstrap LangGraph + Deep Agents Project Skeleton

This ExecPlan is a living document. The sections `Progress`, `Surprises & Discoveries`, `Decision Log`, and `Outcomes & Retrospective` must be kept up to date as work proceeds.

This plan is maintained in accordance with `PLANS.md`.

## Purpose / Big Picture

Phase 1 creates a runnable, testable project skeleton for the AML four-agent pipeline without implementing business logic. After this change, a contributor can install dependencies, run smoke tests, compile a LangGraph workflow, and confirm runtime contract artifacts are isolated under `runtime/contracts/`.

## Progress

- [x] (2026-02-25 18:32Z) Reviewed `PLANS.md`, `AGENTS.md`, and Phase 1 requirements in `docs/implementation_plan.md`.
- [x] (2026-02-25 18:33Z) Locked dependency strategy to pinned baseline versions.
- [x] (2026-02-25 18:36Z) Initialized project metadata and dependency declarations (`pyproject.toml`, `uv.lock`, `.python-version`, `.venv`).
- [x] (2026-02-25 18:37Z) Created Phase 1 filesystem skeleton under `src/`, `tests/`, `examples/`, and `runtime/contracts/`.
- [x] (2026-02-25 18:38Z) Added runtime artifact policy in `.gitignore` and implemented runtime path helpers.
- [x] (2026-02-25 18:39Z) Implemented `PipelineState` contract and LangGraph workflow skeleton.
- [x] (2026-02-25 18:40Z) Added and executed smoke tests for imports, state contract, graph compile/routing, and runtime-dir idempotence.
- [x] (2026-02-25 18:41Z) Recorded implementation outcomes and completion notes in this ExecPlan.

## Surprises & Discoveries

- Observation: The original dependency set in `docs/implementation_plan.md` was resolver-incompatible with `langgraph==1.0.5`.
  Evidence: `uv add` failed because `langgraph==1.0.5` requires `langchain-core>=1.0` while `langchain>=0.3,<1.0` requires `langchain-core<1.0`.

- Observation: Repository had no `.gitignore` after initialization.
  Evidence: `cat .gitignore` initially returned “No such file or directory”.

- Observation: Pytest collection failed with duplicate test module basenames in different folders.
  Evidence: import mismatch between `tests/agents/test_imports.py` and `tests/tools/test_imports.py`.

- Observation: Tests could not import from `src` until repository root was explicitly added to `sys.path`.
  Evidence: `ModuleNotFoundError: No module named 'src'` during first test run.

## Decision Log

- Decision: Scope this ExecPlan strictly to Phase 1 Foundation from `docs/implementation_plan.md`.
  Rationale: Keeps deliverables independently verifiable and minimizes spillover into tools/agent logic.
  Date/Author: 2026-02-25 / Codex

- Decision: Use pinned baseline dependency constraints rather than fully floating versions.
  Rationale: Improves reproducibility while preserving compatibility flexibility.
  Date/Author: 2026-02-25 / Codex

- Decision: Update LangChain constraints from `<1.0` to `>=1.0,<2.0` to satisfy `langgraph==1.0.5`.
  Rationale: Required to resolve dependency graph successfully with modern LangGraph.
  Date/Author: 2026-02-25 / Codex

- Decision: Keep node implementations as placeholders without external model/tool calls.
  Rationale: Phase 1 objective is structural readiness, not behavioral implementation.
  Date/Author: 2026-02-25 / Codex

- Decision: Add `tests/conftest.py` to place repository root on import path.
  Rationale: Ensures `src.*` imports work in a docs-to-code bootstrap repository not yet packaged as an installable module.
  Date/Author: 2026-02-25 / Codex

## Outcomes & Retrospective

Phase 1 was completed end-to-end. The repository now has project metadata, a dependency-locked environment, a full directory skeleton, runtime artifact isolation policy, a typed workflow state contract, a compilable LangGraph skeleton, and smoke tests proving baseline behavior.

Acceptance evidence:

- `UV_CACHE_DIR=.uv-cache uv run pytest -q` -> `8 passed in 0.09s`
- `git check-ignore -v runtime/contracts` confirms `runtime/` is ignored by `.gitignore`

What remains for Phase 2:

- Implement concrete deterministic tools in `src/tools/*.py`
- Add tool-level unit tests beyond import smoke checks

Lessons learned:

- Phase plans should pre-validate cross-package compatibility (`langgraph` with `langchain`) before lock-in.
- Test module names must be unique across directories unless test packages are explicitly namespaced.

## Context and Orientation

This repository started docs-only and now includes minimal executable scaffolding. Files introduced in this phase:

- Configuration: `src/config.py`
- Workflow contracts: `src/workflow/state.py`
- Workflow skeleton: `src/workflow/graph.py`
- Test bootstrap: `tests/conftest.py`
- Smoke tests: `tests/agents/test_agent_imports.py`, `tests/tools/test_tool_imports.py`, `tests/workflow/test_graph_smoke.py`, `tests/workflow/test_state_contract.py`

A “CompiledStateGraph” in this repository is the object returned from `build_workflow()` in `src/workflow/graph.py` after adding nodes and edges and calling `compile()`.

## Plan of Work

Implemented sequence:

1. Initialize package metadata and resolve/install dependencies.
2. Create project folder/file skeleton matching implementation plan.
3. Add runtime artifact ignore policy and runtime directory helper functions.
4. Define typed state contract and build placeholder workflow graph.
5. Add smoke tests and run validation.
6. Capture outcomes and deviations in this living document.

## Concrete Steps

All commands were run from:

    /Users/learningmachine/Documents/Python-dev/red_flag_simulations

Executed commands:

    UV_CACHE_DIR=.uv-cache uv init --python 3.13 --name red-flag-simulations
    UV_CACHE_DIR=.uv-cache uv add "langgraph==1.0.5" "langchain>=1.0,<2.0" "langchain-anthropic>=1.0,<2.0" "langchain-openai>=1.0,<2.0" "deepagents>=0.0.1,<1.0"
    UV_CACHE_DIR=.uv-cache uv add --dev "pytest>=8,<9"
    mkdir -p plans src/agents src/prompts src/schemas src/tools src/workflow src/ontology tests/agents tests/tools tests/workflow examples runtime/contracts
    UV_CACHE_DIR=.uv-cache uv run pytest -q
    git check-ignore -v runtime/contracts

## Validation and Acceptance

Validation command:

    UV_CACHE_DIR=.uv-cache uv run pytest -q

Observed:

    ........                                                                 [100%]
    8 passed in 0.09s

Runtime artifact policy check:

    .gitignore:7:runtime/  runtime/contracts

Acceptance criteria met:

1. Tests pass with zero failures.
2. Graph compiles and routing behavior is verified.
3. Runtime output path is ignored and helper is idempotent.
4. Core Phase 1 interfaces are present and importable.

## Idempotence and Recovery

- Directory creation remains idempotent via `mkdir -p`.
- Runtime directory creation is idempotent via `ensure_runtime_dirs()`.
- Dependency install can be retried with:

    UV_CACHE_DIR=.uv-cache uv lock --refresh
    UV_CACHE_DIR=.uv-cache uv sync

- If resolver conflicts recur, adjust only conflicting bounds and document the change in `Decision Log`.

## Artifacts and Notes

Key evidence:

    $ UV_CACHE_DIR=.uv-cache uv run pytest -q
    ........                                                                 [100%]
    8 passed in 0.09s

    $ git check-ignore -v runtime/contracts
    .gitignore:7:runtime/  runtime/contracts

## Interfaces and Dependencies

Runtime dependencies currently declared:

- `langgraph==1.0.5`
- `langchain>=1.0,<2.0`
- `langchain-anthropic>=1.0,<2.0`
- `langchain-openai>=1.0,<2.0`
- `deepagents>=0.0.1,<1.0`

Dev dependencies:

- `pytest>=8,<9`

Phase 1 interfaces now available:

- `src.workflow.state.PipelineStatus`
- `src.workflow.state.PipelineState`
- `src.workflow.graph.specifier_node`
- `src.workflow.graph.seeder_node`
- `src.workflow.graph.simulator_node`
- `src.workflow.graph.verifier_node`
- `src.workflow.graph.should_iterate`
- `src.workflow.graph.build_workflow`
- `src.config.get_model_provider`
- `src.config.runtime_contracts_dir`
- `src.config.ensure_runtime_dirs`

Change note: Updated dependency constraints from `langchain>=0.3,<1.0` to `langchain>=1.0,<2.0` due resolver incompatibility with `langgraph==1.0.5`; this was required to complete Phase 1 with a locked environment.
