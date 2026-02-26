# Phase 2 Tools ExecPlan: Build Searchable Tool Catalog and Deterministic Simulation Tooling

This ExecPlan is a living document. The sections `Progress`, `Surprises & Discoveries`, `Decision Log`, and `Outcomes & Retrospective` must be kept up to date as work proceeds.

This plan must be maintained in accordance with `PLANS.md`.

This plan builds directly on `plans/phase1_foundation_execplan.md`, which established the package skeleton, baseline dependencies, runtime directory policy, and workflow/state stubs.

## Purpose / Big Picture

Phase 2 creates the executable tool layer that all agents depend on. After this phase, a contributor can search a catalog of available tools, load only a relevant subset into an agent context, and run deterministic simulation primitives drawn from core logic plus AMLgentex and AMLSim techniques. This is the first phase that makes the system capable of concrete simulation behavior rather than skeleton-only scaffolding.

The user-visible outcome is a working tool-discovery flow and callable tool implementations that can be validated independently of full agent orchestration. You will be able to run tests and a small command-line demonstration showing catalog search results, subset loading with dependency resolution, and deterministic outputs when a fixed seed is provided.

## Progress

- [x] (2026-02-26 00:00Z) Reviewed `docs/implementation_plan.md` Phase 2 requirements and confirmed they include catalog search + dynamic subset loading.
- [x] (2026-02-26 00:01Z) Confirmed current repo state for Phase 2: `src/tools/*.py` files exist but are empty.
- [x] (2026-02-26 00:02Z) Authored this Phase 2 Execution Plan.
- [ ] Add Phase 2 dependencies for numeric, graph, and synthetic-data utilities.
- [ ] Implement core deterministic tools (`io`, `distributions`, `entities`, `transactions`, `networks`, `validation`).
- [ ] Implement AMLgentex-derived wrappers.
- [ ] Implement AMLSim-derived wrappers.
- [ ] Implement tool metadata catalog and registry.
- [ ] Implement discovery/search/spec/subset-loading layer.
- [ ] Register all implemented tools and enforce deterministic behavior contracts.
- [ ] Add comprehensive Phase 2 tests (unit, discovery, dependency resolution, determinism).
- [ ] Add a small runnable demo proving discovery and subset loading.
- [ ] Update this plan with final outcomes, evidence, and lessons learned.

## Surprises & Discoveries

- Observation: All Phase 2 tool files are present but currently empty, so there is no legacy implementation risk for these modules.
  Evidence: `wc -l src/tools/*.py` returns `0` lines for `io.py`, `distributions.py`, `entities.py`, `transactions.py`, `networks.py`, and `validation.py`.

- Observation: The design now expects dynamic tool loading, but there is no existing catalog/registry abstraction yet.
  Evidence: `src/tools/` currently has no `catalog.py`, `discovery.py`, or `registry.py` implementation.

- Observation: Phase 1 currently has only smoke tests, so Phase 2 must establish the first behavior-heavy test corpus.
  Evidence: existing tests verify imports and workflow skeleton behavior only.

## Decision Log

- Decision: Keep tool discovery deterministic and local by default, using metadata search rather than embedding/tool-calling an external search service.
  Rationale: Deterministic local search makes tests stable and avoids network dependence.
  Date/Author: 2026-02-26 / Codex

- Decision: Use a two-layer tool architecture: metadata catalog (`catalog.py`) and callable registry (`registry.py`) bridged by discovery/loading (`discovery.py`).
  Rationale: Separating metadata from callables keeps selection logic testable and supports dependency resolution cleanly.
  Date/Author: 2026-02-26 / Codex

- Decision: Enforce subset limits in loading (`default=12`, `hard_max=20`) exactly as current design docs specify.
  Rationale: Prevents context overload and aligns with system-level design decisions.
  Date/Author: 2026-02-26 / Codex

- Decision: Implement Phase 2 in milestones where each milestone ends with runnable tests.
  Rationale: Reduces integration risk and allows safe partial progress in a large tool surface area.
  Date/Author: 2026-02-26 / Codex

- Decision: Implement metadata catalog and discovery only after concrete tools/wrappers exist.
  Rationale: Avoids speculative catalog definitions and signature drift while tool behavior is still being built.
  Date/Author: 2026-02-26 / Codex

## Outcomes & Retrospective

Phase 2 is not implemented yet. This section must be updated at each major milestone and at completion with what was delivered, what was deferred, and evidence of behavior.

Expected completion outcomes are:

1. Agents can discover and load only relevant tool subsets.
2. Core + AMLgentex + AMLSim wrappers are callable via LangChain tools.
3. Determinism and dependency resolution are validated by automated tests.

## Context and Orientation

The repository root is `/Users/learningmachine/Documents/Python-dev/red_flag_simulations`. Phase 1 has already created the Python project and folder skeleton. The next work must happen primarily in `src/tools/` and `tests/tools/`.

You will implement new modules:

- `src/tools/catalog.py` for tool metadata definitions and catalog construction.
- `src/tools/registry.py` for callable registration and access.
- `src/tools/discovery.py` for catalog querying, spec retrieval, dependency resolution, and subset loading.
- `src/tools/seeding.py` for deterministic root/effective/tool seed derivation helpers.
- `src/tools/patterns.py`, `src/tools/scheduling.py`, and `src/tools/monitoring.py` for new technique families.

You will fill existing empty modules:

- `src/tools/io.py`
- `src/tools/distributions.py`
- `src/tools/entities.py`
- `src/tools/transactions.py`
- `src/tools/networks.py`
- `src/tools/validation.py`

In this plan, a “tool” means a Python function exposed to agents through LangChain’s tool interface. A “catalog” means metadata only, not executable code. A “registry” means the executable mapping from stable tool IDs to Python callables. A “subset load” means selecting only some registered tools for a given agent invocation after dependency expansion.

## Plan of Work

### Milestone 1: Dependencies and core deterministic tools

Create the dependency baseline required for numeric sampling, graph analysis, and synthetic entity generation, then implement core deterministic tools first. At the end of this milestone, core simulation primitives must be fully executable and testable without any metadata catalog or discovery layer.

Edit `pyproject.toml` to add Phase 2 runtime dependencies:

- `numpy>=2,<3`
- `pandas>=2.2,<3`
- `networkx>=3.4,<4`
- `scipy>=1.13,<2`
- `Faker>=26,<40`

In `src/tools/io.py` implement:

- `def read_contract(path: str) -> dict[str, Any]`
- `def write_contract(path: str, data: dict[str, Any]) -> str`

`write_contract` must reject writes outside `runtime/contracts/` (absolute or relative traversal attempts) and return the normalized path string when successful.

In `src/tools/distributions.py` implement:

- `def sample_distribution(family: str, params: dict[str, Any], count: int, seed: int | None = None) -> list[float]`

Supported `family` values:

- `normal`
- `truncated_normal`
- `lognormal`
- `truncated_lognormal`
- `uniform`
- `exponential`
- `poisson`

Use `numpy.random.default_rng(seed)` and return plain Python numeric lists.

In `src/tools/entities.py` implement:

- `def create_entities(specs: list[dict[str, Any]], seed: int | None = None) -> list[dict[str, Any]]`
- `def create_accounts(entity_ids: list[str], specs: list[dict[str, Any]], seed: int | None = None) -> list[dict[str, Any]]`

Use Faker seeded from `seed` when provided; generate stable synthetic IDs and account numbers.

In `src/tools/transactions.py` implement:

- `def create_transaction(from_account_id: str | None, to_account_id: str | None, amount: float, timestamp: str, channel: str, transaction_type: str) -> dict[str, Any]`
- `def apply_temporal_pattern(txns: list[dict[str, Any]], pattern: str, params: dict[str, Any], seed: int | None = None) -> list[dict[str, Any]]`

In `src/tools/networks.py` implement:

- `def create_network_topology(topology_type: str, params: dict[str, Any], seed: int | None = None) -> dict[str, Any]`

Support:

- `funnel`
- `fan_out`
- `chain`
- `hub_spoke`
- `round_trip`
- `bipartite`

In `src/tools/validation.py` implement:

- `def set_random_seed(seed: int) -> int`
- `def validate_constraints(data: dict[str, Any], ontology: dict[str, Any] | None = None) -> dict[str, Any]`

`validate_constraints` must, at minimum, check referential consistency and basic required fields and return `{ "passed": bool, "errors": list[str], "warnings": list[str] }`.

In `src/tools/seeding.py` define and implement deterministic seeding utilities:

- `def derive_effective_seed(root_seed: int | None, seeded_contract: dict[str, Any], run_id: str, iteration: int, seed_version: str = "v1") -> int`
- `def derive_tool_seed(effective_seed: int, tool_id: str, call_index: int, seed_version: str = "v1") -> int`

Document the policy in code comments and docstrings:
- `root_seed` optional (`seed_strategy="provided"` when present).
- deterministic fallback (`seed_strategy="derived"`) when `root_seed` is absent.
- `seed_version` controls derivation policy evolution.

### Milestone 2: AMLgentex-derived wrappers

Implement wrappers and helper functions for techniques documented in `docs/amlgentex_sim_techniques.md` in a way that remains deterministic under seed control.

In `src/tools/patterns.py` implement wrappers for normal and SAR pattern generators listed in the design doc. In `src/tools/scheduling.py` implement scheduler and duration sampling functions. Reuse `sample_distribution` where practical rather than duplicating sampling logic.

At this milestone, at least one function from each AMLgentex category must be fully implemented and ready for subsequent catalog registration: spatial, temporal behavior, normal pattern, SAR pattern, and utility.

### Milestone 3: AMLSim-derived wrappers

Implement wrappers and helper functions for techniques in `docs/amlsim_sim_techniques.md`, especially unique scheduling and monitoring functions.

In `src/tools/scheduling.py` implement multimode scheduling, alert windows, and decentralized start steps. In `src/tools/patterns.py` implement random-walk, stack, and bipartite-homogeneous helpers. In `src/tools/monitoring.py` implement transaction counters and network diameter tracking.

Ensure wrappers are complete and deterministic before introducing metadata/discovery abstractions.

### Milestone 4: Tool metadata, discovery, registration, and LangChain exposure

Implement catalog/discovery only after concrete tools from milestones 1-3 exist. Metadata must be generated from actual callables/signatures rather than speculative definitions.

Implement in `src/tools/catalog.py`:

- `ToolSource = Literal["core", "amlgentex", "amlsim"]`
- `ToolCategory = Literal["io", "spatial", "temporal", "amount", "pattern", "network", "validation", "monitoring"]`
- `@dataclass(frozen=True) class ToolSpec` with fields:
  - `tool_id: str`
  - `display_name: str`
  - `source: ToolSource`
  - `category: ToolCategory`
  - `description: str`
  - `tags: tuple[str, ...]`
  - `deterministic: bool`
  - `depends_on: tuple[str, ...]`
  - `module_path: str`
  - `callable_name: str`
- `def build_catalog() -> dict[str, ToolSpec]`
- `CATALOG: dict[str, ToolSpec] = build_catalog()`

Implement in `src/tools/registry.py`:

- `def build_registry() -> dict[str, Callable[..., Any]]`
- `REGISTRY: dict[str, Callable[..., Any]] = build_registry()`
- `def get_tool_callable(tool_id: str) -> Callable[..., Any]` (raises `KeyError` with readable message)

Implement in `src/tools/discovery.py`:

- `DEFAULT_SUBSET_LIMIT = 12`
- `HARD_SUBSET_LIMIT = 20`
- `def search_tool_catalog(query: str, tags: list[str] | None = None, top_k: int = 10, source: str | None = None, category: str | None = None) -> list[dict[str, Any]]`
- `def get_tool_spec(tool_id: str) -> dict[str, Any]`
- `def resolve_dependencies(tool_ids: list[str]) -> list[str]` (topological-like deterministic expansion order)
- `def load_tool_subset(tool_ids: list[str], limit: int = DEFAULT_SUBSET_LIMIT) -> list[Callable[..., Any]]`

Search scoring must be deterministic and simple:

- Start at score `0`.
- Add `+5` for exact `tool_id` match.
- Add `+3` for tag match.
- Add `+1` per query token found in `display_name` or `description`.
- Sort by descending score, then ascending `tool_id` for tie-break.

Expose callable tools through LangChain wrappers while preserving direct Python-call interfaces for unit tests.

Add helper in `src/tools/registry.py`:

- `def load_langchain_tools(tool_ids: list[str], limit: int = 12) -> list[Any]`

This function must call `load_tool_subset`, wrap each callable with LangChain tool decorators or adapter objects, and preserve tool names equal to `tool_id` for consistent prompt references.

### Milestone 5: Test hardening and discovery demonstration

After catalog/discovery and LangChain wrappers are complete, harden the test matrix and add a runnable demonstration proving subset loading works from real metadata.

Write exhaustive tests for:

- Catalog integrity (unique IDs, valid dependencies, valid registry linkages)
- Search ranking determinism
- Dependency resolution ordering and cycle handling
- Subset limit enforcement
- Core tool behavior and deterministic replay with same seed
- Wrapper availability for both AMLgentex and AMLSim families

## Concrete Steps

All commands must run from:

    /Users/learningmachine/Documents/Python-dev/red_flag_simulations

1. Add dependencies.

    UV_CACHE_DIR=.uv-cache uv add "numpy>=2,<3" "pandas>=2.2,<3" "networkx>=3.4,<4" "scipy>=1.13,<2" "Faker>=26,<40"

2. Implement modules in this order.

    src/tools/io.py
    src/tools/distributions.py
    src/tools/entities.py
    src/tools/transactions.py
    src/tools/networks.py
    src/tools/validation.py
    src/tools/seeding.py
    src/tools/scheduling.py
    src/tools/patterns.py
    src/tools/monitoring.py
    src/tools/catalog.py
    src/tools/registry.py
    src/tools/discovery.py

3. Add tests.

    tests/tools/test_catalog.py
    tests/tools/test_discovery.py
    tests/tools/test_registry.py
    tests/tools/test_io.py
    tests/tools/test_distributions.py
    tests/tools/test_entities.py
    tests/tools/test_transactions.py
    tests/tools/test_networks.py
    tests/tools/test_validation.py
    tests/tools/test_scheduling.py
    tests/tools/test_patterns.py
    tests/tools/test_monitoring.py

4. Run tests repeatedly while implementing.

    UV_CACHE_DIR=.uv-cache uv run pytest -q tests/tools

5. Run full suite before completion.

    UV_CACHE_DIR=.uv-cache uv run pytest -q

6. Run a small discovery + subset demonstration.

    UV_CACHE_DIR=.uv-cache uv run python - <<'PY'
    from src.tools.discovery import search_tool_catalog, load_tool_subset

    hits = search_tool_catalog(query="sar fan out scheduling", top_k=5)
    print("TOP HITS:", [h["tool_id"] for h in hits])

    subset = load_tool_subset([h["tool_id"] for h in hits], limit=12)
    print("LOADED:", [fn.__name__ for fn in subset])
    PY

## Validation and Acceptance

Phase 2 is accepted only when all behaviors below are demonstrable:

1. Catalog search returns relevant, ranked tool IDs for SAR and normal-pattern queries.
2. `get_tool_spec` returns complete metadata with deterministic/dependency fields.
3. `load_tool_subset` resolves dependencies and enforces max limits.
4. Core deterministic tools produce identical outputs under identical seeds.
5. AMLgentex and AMLSim wrapper functions are both cataloged and callable.
6. LangChain tool wrappers can be produced for a selected subset without loading full catalog.
7. `UV_CACHE_DIR=.uv-cache uv run pytest -q tests/tools` passes fully.
8. `UV_CACHE_DIR=.uv-cache uv run pytest -q` passes repository-wide.
9. `derive_effective_seed` is deterministic for identical inputs.
10. `derive_tool_seed` is deterministic for identical inputs.
11. Replay invariance is demonstrated for same seed inputs (`root_seed` provided and absent paths).

## Test Cases and Scenarios

Create tests that prove behavior, not only imports:

- Search scenario: query `"fan_out sar"` returns SAR fan-out tools in top ranks.
- Dependency scenario: loading tool `sar_stack` also loads required helpers (for example, scheduler and amount sampler).
- Limit scenario: requesting 30 tools with `limit=12` fails with explicit error message.
- Determinism scenario: run `sample_distribution` twice with same seed and params; results are identical.
- Seeding scenario: run `derive_effective_seed` twice with identical inputs; results are identical.
- Tool sub-seed scenario: run `derive_tool_seed` twice with identical inputs; results are identical.
- IO guardrail scenario: writing outside `runtime/contracts/` raises `ValueError`.
- Network scenario: each topology function returns structurally valid nodes and edges.
- Wrapper scenario: at least one AMLgentex and one AMLSim wrapper are callable and return typed dictionaries/lists.

## Idempotence and Recovery

The implementation sequence is additive and safe to rerun. If dependency installation fails due to resolver or network issues, retry using:

    UV_CACHE_DIR=.uv-cache uv lock --refresh
    UV_CACHE_DIR=.uv-cache uv sync

If tests fail in later milestones, keep earlier milestone behavior passing and isolate new failures by running file-scoped tests in `tests/tools/` before full-suite runs. Never bypass subset-limit or path-safety checks as a temporary workaround; fix call sites instead.

## Artifacts and Notes

Capture concise evidence snippets during implementation, including:

    $ UV_CACHE_DIR=.uv-cache uv run pytest -q tests/tools
    ...
    2x passed in 0.xx s

    $ UV_CACHE_DIR=.uv-cache uv run python - <<'PY'
    from src.tools.discovery import search_tool_catalog
    print(search_tool_catalog("sar cycle", top_k=3))
    PY
    [{'tool_id': 'sar_cycle', ...}, ...]

    $ UV_CACHE_DIR=.uv-cache uv run python - <<'PY'
    from src.tools.distributions import sample_distribution
    print(sample_distribution('uniform', {'low': 1, 'high': 2}, 3, seed=7))
    print(sample_distribution('uniform', {'low': 1, 'high': 2}, 3, seed=7))
    PY
    [1.625..., 1.897..., 1.775...]
    [1.625..., 1.897..., 1.775...]

## Interfaces and Dependencies

At Phase 2 completion, the following interfaces must exist.

In `src/tools/catalog.py`:

    ToolSource
    ToolCategory
    @dataclass(frozen=True) ToolSpec
    build_catalog() -> dict[str, ToolSpec]
    CATALOG: dict[str, ToolSpec]

In `src/tools/registry.py`:

    build_registry() -> dict[str, Callable[..., Any]]
    REGISTRY: dict[str, Callable[..., Any]]
    get_tool_callable(tool_id: str) -> Callable[..., Any]
    load_langchain_tools(tool_ids: list[str], limit: int = 12) -> list[Any]

In `src/tools/discovery.py`:

    search_tool_catalog(query: str, tags: list[str] | None = None, top_k: int = 10, source: str | None = None, category: str | None = None) -> list[dict[str, Any]]
    get_tool_spec(tool_id: str) -> dict[str, Any]
    resolve_dependencies(tool_ids: list[str]) -> list[str]
    load_tool_subset(tool_ids: list[str], limit: int = 12) -> list[Callable[..., Any]]

Core tool interfaces:

    read_contract(path: str) -> dict[str, Any]
    write_contract(path: str, data: dict[str, Any]) -> str
    sample_distribution(family: str, params: dict[str, Any], count: int, seed: int | None = None) -> list[float]
    create_entities(specs: list[dict[str, Any]], seed: int | None = None) -> list[dict[str, Any]]
    create_accounts(entity_ids: list[str], specs: list[dict[str, Any]], seed: int | None = None) -> list[dict[str, Any]]
    create_transaction(...) -> dict[str, Any]
    apply_temporal_pattern(...) -> list[dict[str, Any]]
    create_network_topology(...) -> dict[str, Any]
    set_random_seed(seed: int) -> int
    validate_constraints(data: dict[str, Any], ontology: dict[str, Any] | None = None) -> dict[str, Any]
    derive_effective_seed(root_seed: int | None, seeded_contract: dict[str, Any], run_id: str, iteration: int, seed_version: str = "v1") -> int
    derive_tool_seed(effective_seed: int, tool_id: str, call_index: int, seed_version: str = "v1") -> int

Wrapper coverage requirements:

- AMLgentex-derived spatial, temporal, normal-pattern, SAR-pattern, and utility wrappers are implemented and cataloged.
- AMLSim-derived scheduling, pattern/topology, amount, and monitoring wrappers are implemented and cataloged.

## Assumptions and Defaults

- Python target remains `>=3.13`.
- The project continues using `UV_CACHE_DIR=.uv-cache` for sandbox-safe dependency operations.
- Tool subset limits remain `default=12`, `hard_max=20` unless updated in design docs.
- Determinism is defined as identical outputs for identical input arguments and identical seed.

Change note: Revised milestone order so metadata/catalog/discovery is implemented only after core and wrapper tools are concrete, reducing signature drift and speculative catalog work.
