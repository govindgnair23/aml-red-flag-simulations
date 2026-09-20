# Phase 2 Tools ExecPlan: Reuse AMLgentex Functions and Port AMLSim Java Techniques to Python

This ExecPlan is a living document. The sections `Progress`, `Surprises & Discoveries`, `Decision Log`, and `Outcomes & Retrospective` must be kept up to date as work proceeds.

This plan must be maintained in accordance with `PLANS.md`.

This plan builds directly on `plans/phase1_foundation_execplan.md`, which established the package skeleton, baseline dependencies, runtime directory policy, and workflow/state stubs.

## Purpose / Big Picture

Phase 2 creates the executable tool layer that all agents depend on. After this phase, a contributor can search a catalog of available tools, load only a relevant subset into an agent context, and run deterministic simulation primitives drawn from core logic plus AMLgentex and AMLSim techniques. This is the first phase that makes the system capable of concrete simulation behavior rather than skeleton-only scaffolding.

The user-visible outcome is a working tool-discovery flow and callable tool implementations that can be validated independently of full agent orchestration. You will be able to run tests and a small command-line demonstration showing catalog search results, subset loading with dependency resolution, and deterministic outputs when a fixed seed is provided.

Source policy for Phase 2 is explicit:
- AMLgentex techniques are reused from existing Python references in `references/amlgentex/*` through adapter wrappers.
- AMLSim techniques that originate in Java are ported to native Python implementations using `references/amlsim/*` as behavioral references.
- Java runtime dependencies and Java invocation paths are out of scope for Phase 2.

## Progress

- [x] (2026-02-26 00:00Z) Reviewed `docs/implementation_plan.md` Phase 2 requirements and confirmed they include catalog search + dynamic subset loading.
- [x] (2026-02-26 00:01Z) Confirmed current repo state for Phase 2: `src/tools/*.py` files exist but are empty.
- [x] (2026-02-26 00:02Z) Authored this Phase 2 Execution Plan.
- [x] (2026-02-26 23:40Z) Added Phase 2 dependencies (`numpy`, `pandas`, `networkx`, `scipy`, `Faker`) to `pyproject.toml` and lockfile.
- [x] (2026-02-26 23:44Z) Implemented core deterministic tools in `src/tools/io.py`, `src/tools/distributions.py`, `src/tools/entities.py`, `src/tools/transactions.py`, `src/tools/networks.py`, `src/tools/validation.py`, and `src/tools/seeding.py`.
- [x] (2026-02-26 23:47Z) Implemented AMLgentex-derived wrappers in `src/tools/patterns.py` and `src/tools/scheduling.py`.
- [x] (2026-02-26 23:48Z) Implemented AMLSim Tier 1 Python ports in `src/tools/scheduling.py`, `src/tools/patterns.py`, and `src/tools/monitoring.py`.
- [x] (2026-02-26 23:49Z) Applied AMLgentex and AMLSim provenance mapping via catalog metadata (`implementation_mode`, `reference_path`, `parity_level`).
- [x] (2026-02-26 23:50Z) Implemented catalog/registry/discovery stack in `src/tools/catalog.py`, `src/tools/registry.py`, and `src/tools/discovery.py`.
- [x] (2026-02-26 23:52Z) Registered all implemented tools and enabled dependency-resolved subset loading + LangChain tool wrapping.
- [x] (2026-02-26 23:56Z) Added comprehensive Phase 2 tests across `tests/tools/` (49 new/expanded tests).
- [x] (2026-02-26 23:57Z) Ran discovery/subset demonstration command and confirmed ranked search + dependency-expanded loading output.
- [x] (2026-02-26 23:58Z) Updated this plan with completion outcomes, validation evidence, and retrospective notes.
- [x] (2026-02-27 00:06Z) Addressed post-review defects: aligned `generate_targeted_amount` to AMLSim `TargetedTransactionAmount` bounds and refreshed transaction IDs after temporal timestamp rewrites.
- [x] (2026-02-27 00:07Z) Added regression tests in `tests/tools/test_patterns.py` and `tests/tools/test_transactions.py`; re-ran tool suite successfully.
- [x] (2026-02-27 00:08Z) Re-ran full repository test suite after fixes to confirm no cross-module regressions.
- [x] (2026-03-03 00:00Z) Removed `compute_network_diameter` and `track_diameter_over_time` from `src/tools/catalog.py` while keeping implementations in `src/tools/monitoring.py`.
- [x] (2026-03-03 00:01Z) Added catalog/discovery guard tests to enforce non-exposure of removed diameter monitoring tools.
- [x] (2026-03-03 00:02Z) Re-ran targeted and full test sequences for catalog-only removal validation.

## Surprises & Discoveries

- Observation: All Phase 2 tool files are present but currently empty, so there is no legacy implementation risk for these modules.
  Evidence: `wc -l src/tools/*.py` returns `0` lines for `io.py`, `distributions.py`, `entities.py`, `transactions.py`, `networks.py`, and `validation.py`.

- Observation: The design now expects dynamic tool loading, but there is no existing catalog/registry abstraction yet.
  Evidence: `src/tools/` currently has no `catalog.py`, `discovery.py`, or `registry.py` implementation.

- Observation: Phase 1 currently has only smoke tests, so Phase 2 must establish the first behavior-heavy test corpus.
  Evidence: existing tests verify imports and workflow skeleton behavior only.

- Observation: Importing `references.amlgentex` directly executes a broken package initializer (`src.data_creation` dependency not present in this repository).
  Evidence: initial `pytest` collection failed with `ModuleNotFoundError: No module named 'src.data_creation'` from `references/amlgentex/__init__.py`.

- Observation: `apply_temporal_pattern` mutated content-addressed transaction timestamps without refreshing IDs, producing stale IDs.
  Evidence: a single transaction retained the same `id` before/after timestamp rewrite in local reproduction.

- Observation: Diameter monitoring functions were implemented utility helpers but do not need to be agent-selectable in the active tool catalog.
  Evidence: product-direction update requested catalog-only removal while retaining direct module tests/usage.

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

- Decision: AMLgentex integration is adapter-based reuse of existing Python techniques (`implementation_mode="reused"`).
  Rationale: Reduces reimplementation risk and preserves validated AMLgentex behavior while normalizing interfaces.
  Date/Author: 2026-02-26 / Codex

- Decision: AMLSim integration is native Python ports of Java-origin techniques (`implementation_mode="ported"`), with no Java runtime dependency.
  Rationale: Keeps runtime stack Python-only and aligns with project architecture/tooling.
  Date/Author: 2026-02-26 / Codex

- Decision: AMLSim parity verification in Phase 2 is behavioral contract testing rather than Java-output golden matching.
  Rationale: Enables deterministic, CI-friendly validation without cross-language execution coupling.
  Date/Author: 2026-02-26 / Codex

- Decision: Load AMLgentex reference modules by file path for wrappers instead of importing `references.amlgentex` package roots.
  Rationale: Avoids coupling to broken initializer side effects while still reusing reference implementation files.
  Date/Author: 2026-02-26 / Codex

- Decision: Match AMLSim targeted amount bounds exactly (`[min_amount, target]` when target is in range) instead of using heuristic floor adjustments.
  Rationale: Preserves declared contract-level parity and avoids systematic upward skew in generated amounts.
  Date/Author: 2026-02-27 / Codex

- Decision: Recompute transaction IDs after timestamp mutation in temporal transforms.
  Rationale: Transaction IDs are content-addressed hashes; mutating core fields without ID refresh violates identity consistency.
  Date/Author: 2026-02-27 / Codex

- Decision: Keep `compute_network_diameter` and `track_diameter_over_time` in `src/tools/monitoring.py` but remove them from agent-exposed catalog entries.
  Rationale: These are monitoring/analysis utilities and are out of scope for current agent tool selection, while still useful for direct/internal analysis.
  Date/Author: 2026-03-03 / Codex

## Outcomes & Retrospective

Phase 2 is implemented and validated.

Delivered outcomes:

1. Core deterministic tool surface is implemented (`io`, `distributions`, `entities`, `transactions`, `networks`, `validation`, `seeding`).
2. AMLgentex wrapper coverage exists for spatial, temporal, normal pattern, SAR pattern, and utility categories.
3. AMLSim Tier 1 ports are implemented for multimode scheduling, alert windows, decentralized starts, targeted amount, margin deduction, random-walk/stack/bipartite patterns, counters, and diameter monitoring.
4. Catalog, registry, and discovery stack is live with provenance metadata and dependency-aware subset loading.
5. LangChain tool wrappers can be created from dependency-resolved subsets without loading full catalog.

Validation evidence:

- `UV_CACHE_DIR=.uv-cache uv run pytest -q tests/tools` → `49 passed in 0.98s`
- `UV_CACHE_DIR=.uv-cache uv run pytest -q` → `56 passed in 0.95s`
- Discovery demo:
  - `TOP HITS: ['amlgentex_create_sar_cycle_pattern', 'amlgentex_burst_schedule', 'schedule_transactions_multimode', 'amlgentex_select_ml_accounts', 'amlgentex_create_fan_out_pattern']`
  - `LOADED: ['amlgentex_burst_schedule', 'create_transaction', 'apply_margin_deduction', 'calculate_cycle_amounts', 'amlgentex_create_sar_cycle_pattern', 'schedule_transactions_multimode', 'amlgentex_select_ml_accounts', 'sample_distribution', 'amlgentex_create_fan_out_pattern']`
- Determinism spot-check:
  - `sample_distribution('uniform', {'low': 1, 'high': 2}, 3, seed=7)` returned identical outputs across repeated runs.
- Post-review regression check:
  - `uv run pytest -q tests/tools` → `50 passed in 0.91s`
  - `uv run pytest -q` → `57 passed in 1.10s`
- Catalog-only monitoring exposure removal check:
  - `uv run pytest -q tests/tools/test_catalog.py tests/tools/test_discovery.py tests/tools/test_registry.py` → `14 passed in 1.69s`
  - `uv run pytest -q tests/tools/test_monitoring.py` → `3 passed in 0.82s`
  - `uv run pytest -q tests/tools` → `53 passed in 1.40s`
  - `uv run pytest -q` → `60 passed in 0.96s`

Retrospective:

- The references package import hazard was the only non-trivial integration surprise; file-path module loading resolved it cleanly.
- Tier 2 AMLSim ports remain optional and deferred; Tier 1 required scope is complete and tested.
- Post-review fixes tightened AMLSim parity in amount generation and enforced content-hash ID consistency after temporal rewrites.
- Diameter monitoring capabilities remain available as module-level utilities, but are now intentionally excluded from agent discovery/catalog loading.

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

Reference policy:
- `references/amlgentex/*` is the reuse source for AMLgentex wrapper tools.
- `references/amlsim/*` is the algorithm source for AMLSim Python ports.
- All exposed tools must resolve to Python callables under `src/tools` (no JVM/JAR invocation path).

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

Implement adapter-based wrappers for techniques documented in `docs/amlgentex_sim_techniques.md` by reusing existing Python references from `references/amlgentex/*`.

Requirements for each AMLgentex wrapper:
- Normalize signatures to project tool contracts.
- Ensure deterministic seed plumbing for every stochastic path.
- Reuse core sampling helpers where practical (`sample_distribution`) rather than duplicating logic.
- Record provenance metadata with `implementation_mode="reused"` and `reference_path`.

In `src/tools/patterns.py` and `src/tools/scheduling.py`, implement wrappers for normal/SAR patterns and temporal scheduling helpers aligned to AMLgentex behaviors.

At this milestone, at least one callable wrapper from each AMLgentex category must be ready for catalog registration: spatial, temporal behavior, normal pattern, SAR pattern, and utility.

### Milestone 3: AMLSim-derived wrappers

Implement native Python ports for techniques in `docs/amlsim_sim_techniques.md` that originate from Java references in `references/amlsim/*`.

Tiered port scope:
- Tier 1 (required for Phase 2 acceptance):
  - multimode scheduling, alert windows, decentralized start steps,
  - targeted amount and progressive margin deduction,
  - random-walk, stack, and bipartite-homogeneous patterns,
  - transaction counters and network diameter monitoring.
- Tier 2 (optional partial completion in Phase 2):
  - stateful forward chain, mutual-with-history, adaptive periodical batching, and other advanced/stateful typology helpers.

Constraints:
- No Java invocation, JVM dependency, or cross-language runtime bridge is permitted in implementation or tests.
- Every ported tool must be deterministic under seed control and cataloged with `implementation_mode="ported"` and parity metadata.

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
  - `implementation_mode: Literal["core", "reused", "ported"]`
  - `reference_path: str | None`
  - `parity_level: Literal["contract", "partial", "full"]`
- `def build_catalog() -> dict[str, ToolSpec]`
- `CATALOG: dict[str, ToolSpec] = build_catalog()`

Implement in `src/tools/registry.py`:

- `def build_registry() -> dict[str, Callable[..., Any]]`
- `REGISTRY: dict[str, Callable[..., Any]] = build_registry()`
- `def get_tool_callable(tool_id: str) -> Callable[..., Any]` (raises `KeyError` with readable message)

Implement in `src/tools/discovery.py`:

- `DEFAULT_SUBSET_LIMIT = 12`
- `HARD_SUBSET_LIMIT = 20`
- `def search_tool_catalog(query: str, tags: list[str] | None = None, top_k: int = 10, source: str | None = None, category: str | None = None, implementation_mode: str | None = None) -> list[dict[str, Any]]`
- `def get_tool_spec(tool_id: str) -> dict[str, Any]`
- `def resolve_dependencies(tool_ids: list[str]) -> list[str]` (topological-like deterministic expansion order)
- `def load_tool_subset(tool_ids: list[str], limit: int = DEFAULT_SUBSET_LIMIT) -> list[Callable[..., Any]]`

Discovery filters must support provenance-aware narrowing by `source`, `implementation_mode`, and categories/tags.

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
12. No AMLSim tool implementation or test path depends on Java runtime invocation.
13. Tier 1 AMLSim Python ports are implemented and validated with behavioral contract tests.
14. AMLgentex wrappers are provenance-tagged (`implementation_mode="reused"`, `reference_path` set).
15. Catalog/spec responses expose provenance and parity metadata for reused vs ported tools.

## Test Cases and Scenarios

Create tests that prove behavior, not only imports:

- Search scenario: query `"fan_out sar"` returns SAR fan-out tools in top ranks.
- Dependency scenario: loading tool `sar_stack` also loads required helpers (for example, scheduler and amount sampler).
- Limit scenario: requesting 30 tools with `limit=12` fails with explicit error message.
- Determinism scenario: run `sample_distribution` twice with same seed and params; results are identical.
- Seeding scenario: run `derive_effective_seed` twice with identical inputs; results are identical.
- Tool sub-seed scenario: run `derive_tool_seed` twice with identical inputs; results are identical.
- AMLgentex wrapper scenario: reused wrapper outputs are deterministic and schema-compatible under identical seeds.
- AMLSim scheduling scenario: each scheduling mode satisfies documented ordering/spacing invariants.
- AMLSim topology scenario: stack/random-walk/bipartite outputs satisfy structural invariants.
- AMLSim amount scenario: targeted amount and margin deduction satisfy clamp/progression invariants.
- AMLSim monitoring scenario: counter and diameter calculations satisfy expected invariants.
- Provenance scenario: catalog entries expose correct `implementation_mode`, `reference_path`, and `parity_level`.
- Policy scenario: no Java execution path is referenced by ported-tool modules or tests.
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
    # includes: implementation_mode, reference_path, parity_level
    build_catalog() -> dict[str, ToolSpec]
    CATALOG: dict[str, ToolSpec]

In `src/tools/registry.py`:

    build_registry() -> dict[str, Callable[..., Any]]
    REGISTRY: dict[str, Callable[..., Any]]
    get_tool_callable(tool_id: str) -> Callable[..., Any]
    load_langchain_tools(tool_ids: list[str], limit: int = 12) -> list[Any]

In `src/tools/discovery.py`:

    search_tool_catalog(query: str, tags: list[str] | None = None, top_k: int = 10, source: str | None = None, category: str | None = None, implementation_mode: str | None = None) -> list[dict[str, Any]]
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
- Stochastic reused/ported tools accept deterministic seed input directly or through deterministic seed-context plumbing.

## Assumptions and Defaults

- Python target remains `>=3.13`.
- The project continues using `UV_CACHE_DIR=.uv-cache` for sandbox-safe dependency operations.
- Tool subset limits remain `default=12`, `hard_max=20` unless updated in design docs.
- Determinism is defined as identical outputs for identical input arguments and identical seed.
- AMLgentex integration defaults to adapter-based reuse from Python references.
- AMLSim Phase 2 target is contract-level parity validation for required Tier 1 ports; Tier 2 may be partial.
- Full cross-language output parity against Java reference runtime is deferred beyond Phase 2.

Change note: Revised milestone order so metadata/catalog/discovery is implemented only after core and wrapper tools are concrete, reducing signature drift and speculative catalog work.
