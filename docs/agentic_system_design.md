# Agentic System Design

**Related:** [[red_flag_specifier_agent|Specifier Agent]] | [[red_flag_seeder_agent|Seeder Agent]] | [[red_flag_simulator_agent|Simulator Agent]] | [[red_flag_verifier_agent|Verifier Agent]] | [[simulation_ontology|Simulation Ontology]] | [[amlgentex_sim_techniques|AMLgentex Techniques]] | [[amlsim_sim_techniques|AMLSim Techniques]]

---

## Overview

This document captures the overall architecture of the Agentic System for AML Simulations, including the four-agent pipeline, data flow, and open design questions.

### System Purpose

Generate realistic synthetic transaction datasets that match AML red flags defined by regulators (FinCEN, FATF, FFIEC). Unlike traditional approaches with hardcoded patterns, this system uses LLM reasoning to interpret natural language red flag descriptions and generate appropriate simulations.

### Key Differentiators

| Traditional Approach | This System |
|---------------------|-------------|
| Hardcoded graph patterns | LLM interprets natural language |
| New typology = code changes | New typology = new prompt |
| Fixed distribution parameters | Adaptive parameter selection |
| No validation feedback | Closed-loop refinement |

---

## Four-Agent Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        AGENTIC SYSTEM ARCHITECTURE                           │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌─────────────┐     ┌─────────────┐     ┌─────────────┐     ┌────────────┐│
│  │  SPECIFIER  │────▶│   SEEDER    │────▶│  SIMULATOR  │────▶│  VERIFIER  ││
│  │             │     │             │◀────│             │     │            ││
│  │  (Contract) │     │ (Distrib.)  │     │   (Txns)    │     │ (Validate) ││
│  └─────────────┘     └─────────────┘     └─────────────┘     └────────────┘│
│        │                   ▲                                       │        │
│        │                   │            Feedback Loop              │        │
│        │                   └───────────────────────────────────────┘        │
│        │                                                                     │
│        ▼                                                                     │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │                          REFERENCE FILES                               │  │
│  │  • red_flag_data_model.md      - Primitives (Transaction, Entity, etc.) │ │
│  │  • simulation_techniques.md    - Baseline distributions/patterns        │ │
│  │  • amlgentex_sim_techniques.md - Spatial/temporal/pattern techniques    │ │
│  │  • amlsim_sim_techniques.md    - Scheduling/pattern/monitoring methods  │ │
│  │  • simulation_ontology.md      - Domain structure for Simulator          │ │
│  └───────────────────────────────────────────────────────────────────────┘  │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Agent Responsibilities

### 1. Specifier Agent

**Role:** WHAT to simulate

**Type:** LLM Agent (user-facing, interactive)

| Responsibility | Details |
|----------------|---------|
| Parse red flag | Extract constraints from natural language |
| Select primitives | Choose data model elements (Transaction, Entity, etc.) |
| Detect network patterns | Identify aggregation, layering, coordination, etc. |
| Ask user questions | Clarify ambiguous parameters |
| Extend data model | Add new fields/primitives when gaps found |
| Emit contract schema | Structure + constraints (no distributions) |

**Output:** Contract Schema

```yaml
contract_schema:
  primitives: [Transaction, Account, Entity]
  network:
    pattern_type: "aggregation"
    cardinality: "many-to-one"
  parameters:
    - name: "amount"
      constraint: "under $10,000"
      semantic: "currency_amount"
```

**See:** [[red_flag_specifier_agent]]

---

### 2. Seeder Agent

**Role:** HOW to simulate

**Type:** LLM Agent (autonomous, no user interaction)

| Responsibility | Details |
|----------------|---------|
| Select distributions | Map semantic types to statistical families |
| Set parameters | Derive μ, σ, λ, etc. from constraints |
| Select topology | Map pattern_type to concrete network structure |
| Handle iteration feedback | Adjust parameters based on Verifier feedback |
| Extend techniques | Add new distributions when gaps found |
| Emit seeded contract | Distributions + concrete values |

**Inputs:**
- Contract Schema (from Specifier)
- Previous Seeded Contract (from prior iteration, if any)
- Validation Feedback (from Verifier, if any)

**Output:** Seeded Contract

```yaml
seeded_contract:
  parameters:
    - name: "amount"
      distribution:
        family: "truncated_lognormal"
        params: {mu: 9.13, sigma: 0.04, lower: 5000, upper: 9999}
      rationale: "Structuring pattern - cluster near threshold"
```

**See:** [[red_flag_seeder_agent]]

---

### 3. Simulator Agent

**Role:** EXECUTE the simulation

**Type:** LLM Agent with Tools

| Responsibility | Details |
|----------------|---------|
| Interpret contract | Parse seeded contract to determine generation strategy |
| Discover relevant tools | Use catalog search to find matching simulation capabilities |
| Load subset | Load dependency-resolved subset of tools into context |
| Orchestrate tools | Call atomic, deterministic tools in correct order |
| Sample distributions | Use `sample_distribution` tool for all random values |
| Build network | Use `create_network_topology` tool for complex patterns |
| Apply constraints | Use `validate_constraints` tool to check ontology rules |
| Generate transactions | Use `create_transaction` tool for each record |
| Full regeneration | Each iteration regenerates from scratch |

**Why LLM + Tools?**
Contract shapes vary significantly (single account structuring vs. 6-account layering networks). An LLM can interpret diverse contracts without pre-coded logic for each topology type. The Verifier catches any interpretation errors.

**Core Tools (always available):**

| Tool | Purpose |
|------|---------|
| `set_random_seed(seed)` | Initialize RNG from seeded contract `seed_context.effective_seed` |
| `create_entities(specs)` | Create Person/Company/Trust entities |
| `create_accounts(entity_ids, specs)` | Create accounts linked to entities |
| `create_network_topology(type, params)` | Build funnel/chain/hub network |
| `sample_distribution(family, params, count)` | Sample from statistical distribution |
| `create_transaction(...)` | Create single transaction |
| `apply_temporal_pattern(txns, pattern)` | Adjust timestamps |
| `validate_constraints(data)` | Check ontology constraints |

**Discovery/Loading Tools (for large catalogs):**

| Tool | Purpose |
|------|---------|
| `search_tool_catalog(query, tags, top_k)` | Retrieve ranked candidates from tool metadata |
| `get_tool_spec(tool_id)` | Inspect signature, constraints, determinism, dependencies |
| `load_tool_subset(tool_ids)` | Load only selected + dependency-required tools |

**Reproducibility:** Use a seed hierarchy with optional `root_seed`, deterministic `effective_seed`, and per-tool derived `tool_seed` values.

**Inputs:**
- Seeded Contract (from Seeder)

**Output:** Transactions + Entities + Relationships

```yaml
simulator_output:
  success: true
  entities: [...]
  accounts: [...]
  transactions:
    - id: "txn_001"
      amount: 9450.00
      timestamp: "2026-02-20T10:15:00Z"
      channel: "cash"
      to_account_id: "acct_001"
  network: {...}
  metadata: {root_seed: 42, effective_seed: 0xA3F7C2E1, seed_strategy: "provided", seed_version: "v1", ...}
```

**See:** [[red_flag_simulator_agent]] | [[simulation_ontology]]

#### Tool Selector Sub-agent

The Simulator invokes a **Tool Selector sub-agent** as its first action to determine which tools are needed for the current red flag simulation.

**Why a sub-agent?**

| Concern | Without Sub-agent | With Sub-agent |
|---------|-------------------|----------------|
| Context efficiency | Simulator carries full catalog + execution logic | Selection isolated; Simulator gets only needed tools |
| Testability | Selection errors mixed with execution errors | Selection independently testable with golden datasets |
| Model cost | Full reasoning model for search + execution | Cheaper model (e.g., Haiku) can handle selection |
| Domain knowledge | Scattered across prompts | Centralized red flag → tool mapping |

**Sub-agent Specification:**

```
┌─────────────────────────────────────────────────────────────────┐
│                    Tool Selector Sub-agent                       │
├─────────────────────────────────────────────────────────────────┤
│  Invoked by: Simulator Agent (first action)                     │
│  Model: Lighter model preferred (e.g., claude-haiku)            │
│                                                                  │
│  Inputs:                                                         │
│    • red_flag: str (original description)                       │
│    • contract_schema: dict (from Specifier)                     │
│    • seeded_contract: dict (from Seeder)                        │
│                                                                  │
│  Tools:                                                          │
│    • search_tool_catalog(query, tags, top_k)                    │
│    • get_tool_spec(tool_id)                                     │
│    • get_red_flag_hints(red_flag_type) ← optional taxonomy      │
│                                                                  │
│  Output:                                                         │
│    tool_selection:                                               │
│      selected_tool_ids: list[str]                               │
│      execution_hints:                                            │
│        - tool_id: str                                           │
│          purpose: str          # why this tool                  │
│          suggested_params: dict | null                          │
│      rationale: str            # reasoning trace                │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

**Simulator Execution Flow:**

```
Simulator Agent receives seeded_contract
    │
    ▼
┌─────────────────────────────────────┐
│ 1. Invoke Tool Selector sub-agent   │
│    Input: red_flag + contracts      │
│    Output: tool_selection           │
└─────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────┐
│ 2. load_tool_subset(tool_ids)       │
│    Resolves dependencies            │
│    Returns callable tools           │
└─────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────┐
│ 3. Execute simulation               │
│    Uses only selected tools         │
│    Follows execution_hints          │
└─────────────────────────────────────┘
    │
    ▼
Output: transactions + entities + metadata
```

**Golden Dataset Testing:**

The Tool Selector is independently testable:

```yaml
# tests/golden/tool_selector/structuring.yaml
input:
  red_flag: "Multiple cash deposits under $10K within 5 days"
  contract_schema:
    primitives: [Transaction, Account, Entity]
    network: {pattern_type: "aggregation", cardinality: "many-to-one"}
expected:
  selected_tool_ids:
    must_include:
      - create_entities
      - create_accounts
      - sample_distribution
      - create_transaction
    should_include_one_of:
      - create_stack_pattern
      - apply_temporal_pattern
  rationale_contains: ["structuring", "threshold", "temporal"]
```

---

### 4. Verifier Agent

**Role:** VALIDATE outputs

**Type:** Hybrid (LLM for parsing/feedback, deterministic for calculations)

| Responsibility | Details |
|----------------|---------|
| Parse assertions | Translate red flag into quantifiable checks |
| Calculate metrics | Compute values from generated transactions |
| Evaluate pass/fail | Compare metrics to thresholds |
| Generate feedback | Create actionable hints for Seeder |
| Detect unsatisfiable | Identify mathematically impossible constraints |
| Control iteration | Enforce max iterations, convergence |

**Inputs:**
- Contract Schema (from Specifier)
- Seeded Contract (from Seeder)
- Transactions (from Simulator)

**Output:** Validation Report

```yaml
validation_report:
  passed: false
  assertions:
    - name: "max_amount"
      passed: true
      actual: 9847
    - name: "min_amount"
      passed: false
      actual: 6200
      gap: -1800
  feedback:
    violations:
      - parameter: "amount.sigma"
        direction: "decrease"
        magnitude: "reduce by ~30%"
```

**See:** [[red_flag_verifier_agent]]

---

## Data Flow

### Normal Flow (Single Iteration)

```
Red Flag: "Multiple cash deposits under $10K within 5 days"
    │
    ▼
┌─────────────────────────────────────────────────────────┐
│ SPECIFIER                                               │
│   • Identifies: Transaction, Account primitives         │
│   • Extracts: threshold=$10K, window=5 days, cash      │
│   • Asks user: "How many deposits? [6-10]"             │
│   • Emits: Contract Schema                              │
└─────────────────────────────────────────────────────────┘
    │
    ▼ Contract Schema
    │
┌─────────────────────────────────────────────────────────┐
│ SEEDER                                                  │
│   • Selects: truncated_lognormal for amounts           │
│   • Sets: μ=9.13, σ=0.04, upper=9999                   │
│   • Selects: clustered_uniform for timestamps          │
│   • Emits: Seeded Contract                              │
└─────────────────────────────────────────────────────────┘
    │
    ▼ Seeded Contract
    │
┌─────────────────────────────────────────────────────────┐
│ SIMULATOR                                               │
│   • Samples amounts from truncated_lognormal           │
│   • Samples timestamps from clustered_uniform          │
│   • Generates 8 cash deposit transactions              │
│   • Emits: Transaction records                          │
└─────────────────────────────────────────────────────────┘
    │
    ▼ Transactions
    │
┌─────────────────────────────────────────────────────────┐
│ VERIFIER                                                │
│   • Parses: max_amount < 10000, count >= 6, etc.       │
│   • Calculates: max=9847, min=9200, count=8            │
│   • Evaluates: All pass ✓                               │
│   • Emits: PASSED                                       │
└─────────────────────────────────────────────────────────┘
    │
    ▼
Final Output: 8 validated transactions
```

### Iteration Flow (With Feedback)

```
Iteration 1:
    Seeder → Seeded Contract v1
    Simulator → Transactions v1
    Verifier → FAIL (min_amount=6200, expected >8000)
        │
        └─→ Feedback: {decrease amount.sigma by ~30%}

Iteration 2:
    Seeder receives:
      • Original contract schema
      • Seeded Contract v1
      • Feedback: "decrease sigma"
    Seeder → Seeded Contract v2 (sigma: 0.04 → 0.03)
    Simulator → Transactions v2 (full regeneration)
    Verifier → PASS
        │
        ▼
Final Output: Validated transactions
```

---

## Agent Communication Contracts

### Specifier → Seeder

```yaml
# Contract Schema
interface ContractSchema:
  red_flag: string
  version: string
  primitives: list[string]
  network:
    required: bool
    pattern_type: string | null
    cardinality: string | null
  parameters:
    transaction: list[ParameterSpec]
    entity: list[EntitySpec]
    relationship: list[RelationshipSpec]
    # ... other primitives

interface ParameterSpec:
  name: string
  source: "extracted" | "inferred" | "user_input" | "default"
  constraint: string
  semantic: string
```

### Seeder → Simulator

```yaml
# Seeded Contract
interface SeededContract:
  red_flag: string
  version: string
  seed_context:
    root_seed: int | null
    effective_seed: int
    seed_strategy: "provided" | "derived"
    seed_version: string
    derivation_note: string
  parameters:
    # Each parameter has distribution details
    - name: string
      distribution:
        family: string
        params: dict
        truncation: dict | null
      rationale: string
  network:
    topology: string
    params: dict
```

### Simulator → Verifier

```yaml
# Generated Data
interface SimulatorOutput:
  transactions: list[Transaction]
  entities: list[Entity]
  relationships: list[Relationship]
  metadata:
    seeded_contract_id: string
    root_seed: int | null
    effective_seed: int
    seed_strategy: "provided" | "derived"
    seed_version: string
    tool_seed_trace: list[dict] | null
    generation_timestamp: datetime
```

### Verifier → Seeder (Feedback)

```yaml
# Validation Report (on failure)
interface ValidationFeedback:
  passed: false
  iteration: int
  violations:
    - assertion: string
      parameter: string
      direction: "increase" | "decrease" | "tighten" | "widen"
      magnitude: string
      rationale: string
  previous_contract_id: string
```

---

## Design Principles

### 1. Separation of Concerns

| Agent | Knows | Does Not Know |
|-------|-------|---------------|
| Specifier | Red flag semantics, data model | Distributions, simulation |
| Seeder | Distributions, techniques | User intent, validation |
| Simulator | Contract interpretation, tool orchestration | Red flag meaning, quality validation |
| Verifier | Constraint checking, metrics | Distribution selection |

### 2. Specifier Scope Boundary

The Specifier is responsible ONLY for:
- Identifying data elements/objects to simulate
- Extracting constraints from red flag text
- User interaction for clarification

The Specifier does NOT:
- Select distributions (Seeder's job)
- Generate transactions (Simulator's job)
- Validate outputs (Verifier's job)
- Handle iteration feedback (Seeder receives directly)

### 3. Seeder Full Authority

The Seeder can modify anything in response to feedback:
- Distribution parameters (μ, σ, λ, etc.)
- Distribution families (switch lognormal → Pareto)
- Network topology (switch funnel → hub_spoke)
- Structural decisions (add intermediate entities)

### 4. Full Regeneration Per Iteration

The Simulator regenerates all transactions each iteration (not incremental fixes).

**Rationale:**
- Simpler implementation
- Avoids partial update complexity
- Distributions may change fundamentally
- Clean statistical properties guaranteed

### 5. Deterministic Where Possible

| Task | Approach |
|------|----------|
| Natural language parsing | LLM |
| Distribution selection | LLM |
| Contract interpretation | LLM (Simulator) |
| Tool orchestration | LLM (Simulator) |
| Metric calculation | Deterministic |
| Pass/fail evaluation | Deterministic |
| Sampling/generation | Deterministic (tools) |

### 6. Tool Atomicity

Simulator tools are **atomic and deterministic**:
- Each tool performs one well-defined operation
- Given the same seed, tools produce identical outputs
- LLM decides orchestration; tools execute deterministically

### 8. Context-Efficient Tool Loading

Tool catalogs from AMLgentex + AMLSim + core utilities can be too large to keep in-context at once.  
Agents should:
- search catalog metadata first,
- inspect only top-matching specs,
- load a reduced subset with dependency resolution.

**Initial policy:**
- Default max loaded tools per node: `12`
- Hard max loaded tools per node: `20`

### 7. Seed-Based Reproducibility

All randomness is controlled through a deterministic seed hierarchy:
- `root_seed` is optional and can be user/system supplied.
- `effective_seed` is derived deterministically from:
  - `root_seed + seeded_contract + run_id + iteration + seed_version` when `root_seed` is provided, or
  - a deterministic hash fallback from `seeded_contract + run_id + iteration + seed_version` when `root_seed` is absent.
- `tool_seed` is derived deterministically from `effective_seed + tool_id + call_index + seed_version`.
- Tools should use derived per-call/per-tool seeds for stable replay independent of call ordering side effects.

**Planned interfaces (Phase 2 tools):**
- `derive_effective_seed(root_seed, seeded_contract, run_id, iteration, seed_version) -> int`
- `derive_tool_seed(effective_seed, tool_id, call_index, seed_version) -> int`

**Reproducibility scope:**
- Simulation-level reproducibility: same seed context + same tool inputs => same tool outputs.
- End-to-end pipeline reproducibility: also requires stable model/tool orchestration settings, since LLM decisions can introduce nondeterminism.
- Enables testing, debugging, replay, and audit trails.

**Note:** Reproducibility applies to the Simulator agent only. The Specifier, Seeder, and Verifier use LLMs whose outputs may vary. To reproduce a full pipeline run, cache and reuse intermediate artifacts (contract schema, seeded contract).

### 8. Reproducibility Tiers

The system targets **Tier 2: Simulation-Level Reproducibility**.

| Tier | Scope | Guarantee | Mechanism |
|------|-------|-----------|-----------|
| Tier 1 | Tool call | Same seed + inputs = same output | `derive_tool_seed()` |
| **Tier 2** | **Simulation run** | **Same seeded contract = same transactions** | **Seed hierarchy** |
| Tier 3 | Full pipeline | Same red flag = same output | Requires LLM determinism |
| Tier 4 | Historical replay | Reproduce any past run | Requires response caching |

**What Tier 2 guarantees:**
- Given identical `seeded_contract` and `effective_seed`, the Simulator produces identical outputs
- Useful for testing, debugging, and comparing parameter variations

**What Tier 2 does NOT guarantee:**
- Specifier may parse red flags differently across runs
- Seeder may select different distributions across runs
- Verifier feedback may vary across runs

**Implication:** For consistent end-to-end results, save and reuse the `seeded_contract` rather than regenerating from red flag text.

---

## Iteration Protocol

### Configuration

```yaml
iteration_config:
  max_iterations: 5
  convergence_threshold: 0.95    # 95% assertions pass
  improvement_required: true      # Must improve each iteration
  escalation_after_stall: 2      # Escalate if no improvement for N iterations
```

### Termination Conditions

| Condition | Action |
|-----------|--------|
| All assertions pass | Return transactions, success |
| Max iterations reached | Return best attempt + warning |
| Constraints unsatisfiable | Return error + explanation |
| No improvement for 2 iterations | Escalate to user |

### Seeder Iteration Memory

```yaml
seeder_context:
  iteration: 3
  history:
    - iteration: 1
      contract_id: "v1"
      violations: ["min_amount", "count_in_window"]
    - iteration: 2
      contract_id: "v2"
      violations: ["count_in_window"]
      adjustments: [{param: "sigma", from: 0.15, to: 0.10}]
  current_contract_id: "v3"
```

---

## Open Questions

### Architecture Questions

| Question | Options | Current Thinking | Status |
|----------|---------|------------------|--------|
| Should Simulator be LLM-based or deterministic? | LLM + Tools / Deterministic | LLM interprets contract, tools are deterministic | **Decided: LLM + Tools** |
| Should all tools be loaded into context? | Full catalog / Dynamic subset | Dynamic subset via search + dependency-aware loading | **Decided: Dynamic subset** |
| Should Verifier be an LLM agent or deterministic engine? | Hybrid | LLM for parsing, deterministic for calculation | **Decided: Hybrid** |
| Can Seeder request Specifier clarification? | Yes / No | No - Specifier scope is fixed | **Decided: No** |
| Should Simulator be stateful across iterations? | Yes / No | No - full regeneration simpler | **Decided: No** |
| How does Seeder know what already tried? | Memory / Stateless | Receives previous contract + history | **Decided: Memory** |
| How is Simulator reproducibility ensured? | Seed hierarchy / None | Optional root seed + deterministic derivation policy (`v1`) | **Decided: Seed hierarchy** |

### Verifier Questions

| Question | Options | Current Thinking | Status |
|----------|---------|------------------|--------|
| Who defines assertions - Verifier or Specifier? | Verifier derives / Specifier provides | Verifier derives from red flag + contract | **Open** |
| How strict are tolerances? | Configurable / Fixed | Should be per-assertion configurable | **Open** |
| Should Verifier explain failures to user? | Yes / No | Yes, for debugging and trust | **Open** |

### Feedback Questions

| Question | Options | Current Thinking | Status |
|----------|---------|------------------|--------|
| How specific should adjustment hints be? | Direction only / Quantitative | Quantitative where calculable | **Open** |
| Should Seeder always follow hints? | Yes / As guidance | As guidance - Seeder has authority | **Open** |
| What if hint makes other things worse? | Rollback / Continue | Continue and iterate | **Open** |

### Scalability Questions

| Question | Options | Current Thinking | Status |
|----------|---------|------------------|--------|
| LLM call budget per red flag? | Unlimited / Capped | Cap at ~20 calls (5 iterations × 4 agents) | **Open** |
| Batch generation mode? | Yes / No | Future enhancement | **Deferred** |
| Caching of similar red flags? | Yes / No | Future enhancement | **Deferred** |

### Validation Questions

| Question | Options | Current Thinking | Status |
|----------|---------|------------------|--------|
| How to validate Verifier's assertions are correct? | Manual / Automated | Need test suite of canonical red flags | **Open** |
| Ground truth for "correct" simulation? | None / Expert review | Expert review initially | **Open** |
| Should generated data match real SAR distributions? | Yes / No | Unclear - real data has ~90% false positives | **Open** |

---

## Future Enhancements

### Phase 2: Adversarial Dynamics

```
┌──────────────────────┐         ┌──────────────────────┐
│  Launderer Agent     │ ◄─────► │    TMS Model         │
│                      │         │                      │
│  Goal: Move $X       │         │  Goal: Detect        │
│  without alerts      │         │  suspicious activity │
└──────────────────────┘         └──────────────────────┘
         │                                 │
         └─────────────────────────────────┘
                    │
                    ▼
         Evolved strategies,
         TMS improvements
```

### Potential Extensions

| Extension | Description | Priority |
|-----------|-------------|----------|
| Multi-red-flag composition | Combine multiple red flags in one simulation | High |
| Real-world grounding | Use actual OFAC lists, news, corporate records | Medium |
| Institutional views | Single-FI vs cross-FI perspectives | Medium |
| Adversarial mode | Launderer agent vs TMS | Future |
| Benchmark suite | Standard red flags for evaluation | High |

---

## Implementation Roadmap

### Phase 1: Foundation

- [x] Initialize project in repository root
- [x] Add baseline dependencies and lock environment
- [x] Create initial project structure (`src/`, `tests/`, `runtime/`)
- [x] Add runtime artifact policy (`runtime/` gitignored)
- [x] Define `PipelineState` in workflow state module
- [x] Create basic LangGraph workflow skeleton

### Phase 2: Tools

- [ ] Implement tool metadata catalog for core + AMLgentex + AMLSim tools
- [ ] Implement tool discovery (`search_tool_catalog`, `get_tool_spec`) and subset loading (`load_tool_subset`)
- [ ] Implement deterministic core tools (`io`, `distributions`, `entities`, `transactions`, `networks`, `validation`)
- [ ] Implement AMLgentex-derived spatial/temporal/pattern wrappers
- [ ] Implement AMLSim-derived scheduling/pattern/monitoring wrappers
- [ ] Expose selected functions as LangChain tools via registry
- [ ] Add tool-level unit tests, discovery tests, and determinism tests

### Phase 3: Agents

- [ ] Implement Specifier Deep Agent (human-in-the-loop + schema emission)
- [ ] Implement Seeder Deep Agent (catalog search + distribution selection + feedback adjustment)
- [ ] Implement Tool Selector Sub-agent (invoked by Simulator for tool selection)
- [ ] Implement Simulator Deep Agent (invokes Tool Selector, then executes with selected tools)
- [ ] Implement Verifier Deep Agent (hybrid deterministic validation + feedback generation)

### Phase 4: Workflow

- [ ] Wire full LangGraph workflow across all four agents
- [ ] Implement Verifier → Seeder iteration loop with termination rules
- [ ] Add Specifier interrupt handling for user clarifications
- [ ] Create end-to-end example script (`examples/structuring.py`)

### Phase 5: Testing & Validation

- [ ] Add integration tests for each agent
- [ ] Add end-to-end workflow tests across iterations
- [ ] Add reproducibility tests (same seed/contract => same outputs)
- [ ] Build canonical red-flag benchmark suite and metrics
- [ ] Define expert review protocol for simulation quality

- [ ] **Agent golden dataset tests**:
  - [ ] Create `tests/golden/` with per-agent input/expected output pairs:

    | Agent | Golden Inputs | Golden Outputs | Assertion Type |
    |-------|--------------|----------------|----------------|
    | Specifier | Red flag descriptions | Contract schemas | Semantic (structure + primitives) |
    | Seeder | Contract schemas | Seeded contracts | Semantic (distribution families + params) |
    | Tool Selector | Red flag + contracts | Tool selections | Set assertions (must_include, should_include_one_of) |
    | Simulator | Seeded contracts + seed | Transactions + entities | Exact match (deterministic) |
    | Verifier | Outputs + contracts | Validation results | Exact match (deterministic metrics) |

  - [ ] Populate with 10-15 canonical cases per agent covering:
    - Structuring (cash deposits under threshold)
    - Layering (multi-hop fund movement)
    - Fan-out / fan-in patterns
    - Cycle / round-trip patterns
    - Bipartite / stack typologies
  - [ ] Implement test harness with:
    - Exact assertions for deterministic outputs (Simulator tool results, Verifier metrics)
    - Semantic assertions for LLM agents (schema structure, distribution family selection)
    - Optional LLM response stubs for full determinism
  - [ ] Add CI job for golden dataset regression detection

---

## References

- [[red_flag_specifier_agent]] - Specifier agent detailed design
- [[red_flag_seeder_agent]] - Seeder agent detailed design
- [[red_flag_simulator_agent]] - Simulator agent detailed design
- [[red_flag_verifier_agent]] - Verifier agent detailed design
- [[simulation_ontology]] - Simulator domain structure and constraints
- [[simulation_techniques]] - Distribution and topology reference
- [[amlgentex_sim_techniques]] - AMLgentex-derived simulation tool catalog
- [[amlsim_sim_techniques]] - AMLSim-specific scheduling/pattern/monitoring catalog
- [[red_flag_data_model]] - Data model primitives
- [[Red_flag_types]] - Red flag taxonomy
- [[LLM-Based AML Transaction Simulation - Research Notes]] - Research background
