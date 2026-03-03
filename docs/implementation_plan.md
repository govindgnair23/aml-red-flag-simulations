# Implementation Plan: LangChain Deep Agents

**Related:** [[agentic_system_design|System Design]] | [[red_flag_simulator_agent|Simulator Agent]] | [[simulation_ontology|Ontology]]

---

## Summary

Implement the four-agent AML simulation system using **LangChain Deep Agents** framework. Each agent is a Deep Agent with specialized tools, orchestrated via a **LangGraph workflow**, with **file-based communication** for contract handoffs.

---

## Framework Decision

| Requirement | Deep Agents Solution |
|-------------|---------------------|
| Open source | MIT licensed |
| Model-agnostic | Works with Claude, OpenAI, Google, any LangChain model |
| Custom tools | Standard LangChain tool interface |
| User clarification | Human-in-the-loop via LangGraph interrupt |
| Contract handoff | File system tools (`write_file`, `read_file`) |
| Subagent spawning | Built-in `task` tool |

**Why not Claude Agents SDK?** Claude-only, not suitable for open source project requiring model flexibility.

**References:**
- [LangChain Deep Agents Docs](https://docs.langchain.com/oss/python/deepagents/overview)
- [Deep Agents GitHub](https://github.com/langchain-ai/deepagents)

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                    LangGraph Workflow                           │
│  ┌──────────┐   ┌──────────┐   ┌──────────┐   ┌──────────┐    │
│  │ Specifier│──▶│  Seeder  │──▶│ Simulator│──▶│ Verifier │    │
│  │  (node)  │   │  (node)  │   │  (node)  │   │  (node)  │    │
│  └──────────┘   └──────────┘   └──────────┘   └──────────┘    │
│       │                              ▲              │          │
│       │                              │              │          │
│       │                              └──────────────┘          │
│       │                               feedback loop            │
│       ▼                                                        │
│  ┌──────────┐                                                  │
│  │  Human   │  (interrupt for clarification)                   │
│  └──────────┘                                                  │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
              ┌───────────────────────────────┐
              │    runtime/contracts/         │
              │  └── {run_id}/                │
              │     ├── schema.json           │
              │     ├── seeded.json           │
              │     └── output.json           │
              └───────────────────────────────┘
```

---

## Communication Pattern: File-Based

Each agent writes output to filesystem, next agent reads:

```
runtime/contracts/
└── {run_id}/
    ├── schema.json           # Specifier → Seeder
    ├── seeded.json           # Seeder → Simulator
    ├── output.json           # Simulator → Verifier
    └── feedback.json         # Verifier → Seeder (iteration loop)
```

**Benefits:**
- Debugging: inspect intermediate artifacts
- Persistence: resume from any stage
- Audit trail: full history of contracts
- Reproducibility: replay with same contracts

---

## Agent Specifications

### 1. Specifier Agent

**Type:** Deep Agent with human-in-the-loop

**Tools:**

| Tool | Purpose |
|------|---------|
| `ask_user(question, options)` | Clarify ambiguous requirements (triggers interrupt) |
| `parse_red_flag(text)` | Extract structured data from red flag description |
| `extract_primitives(parsed)` | Identify Entity/Account/Transaction requirements |
| `write_contract_schema(schema)` | Write contract schema to filesystem |

**Input:** Red flag description (natural language)
**Output:** `runtime/contracts/{run_id}/schema.json`

---

### 2. Seeder Agent

**Type:** Deep Agent with reference tools

**Tools:**

| Tool | Purpose |
|------|---------|
| `read_contract_schema(path)` | Read schema from Specifier |
| `select_distribution(primitive, constraints)` | Choose appropriate distribution family |
| `attach_rationale(distribution, reason)` | Document selection reasoning |
| `write_seeded_contract(contract)` | Write seeded contract to filesystem |
| `read_feedback(path)` | Read Verifier feedback (iteration loop) |
| `adjust_distribution(current, feedback)` | Modify distribution based on feedback |

**Input:** `runtime/contracts/{run_id}/schema.json` (+ feedback on iterations)
**Output:** `runtime/contracts/{run_id}/seeded.json`

---

### 3. Simulator Agent

**Type:** Deep Agent with generation tools

**Tools:**

| Tool | Purpose |
|------|---------|
| `read_seeded_contract(path)` | Read contract from Seeder |
| `search_tool_catalog(query, tags, top_k)` | Find relevant simulation tools for this contract |
| `load_tool_subset(tool_ids)` | Load only selected tool callables into the agent context |
| `set_random_seed(seed)` | Initialize RNG with `seed_context.effective_seed` from seeded contract |
| `create_entities(specs)` | Create Person/Company/Trust entities |
| `create_accounts(entity_ids, specs)` | Create accounts linked to entities |
| `create_network_topology(type, params)` | Build funnel/chain/hub network |
| `sample_distribution(family, params, count)` | Sample from statistical distribution |
| `create_transaction(from, to, amount, ...)` | Create single transaction |
| `apply_temporal_pattern(txns, pattern)` | Adjust timestamps |
| `validate_constraints(data)` | Check ontology constraints |
| `write_output(data)` | Write generated data to filesystem |

**Input:** `runtime/contracts/{run_id}/seeded.json`
**Output:** `runtime/contracts/{run_id}/output.json`

---

### 4. Verifier Agent

**Type:** Deep Agent with validation tools

**Tools:**

| Tool | Purpose |
|------|---------|
| `read_output(path)` | Read generated data from Simulator |
| `read_seeded_contract(path)` | Read original contract for comparison |
| `calculate_metrics(data, contract)` | Compute statistical metrics |
| `validate_constraints(data, ontology)` | Check constraint satisfaction |
| `evaluate_pass_fail(metrics, thresholds)` | Determine if output passes |
| `generate_feedback(failures)` | Create actionable feedback for Seeder |
| `write_feedback(feedback)` | Write feedback to filesystem |

**Input:** `runtime/contracts/{run_id}/output.json` + `runtime/contracts/{run_id}/seeded.json`
**Output:** `runtime/contracts/{run_id}/feedback.json` (or final approval)

---

## Tool Catalog and Dynamic Loading

Tool count will grow beyond a practical always-loaded context window. Tool functions must be exposed as LangChain tools with searchable metadata, and agents should load only relevant subsets per task.

### Catalog Model

Maintain a structured catalog entry for each tool:

- `tool_id` (stable name)
- `source` (`amlgentex`, `amlsim`, or `core`)
- `category` (`spatial`, `temporal`, `amount`, `pattern`, `network`, `validation`, `io`, `monitoring`)
- `tags` (e.g., `sar`, `fan_out`, `scheduling`, `burstiness`)
- `inputs` and `outputs` schema summary
- `deterministic` flag
- `depends_on` (other tool IDs if required)

### Selection Flow

1. Agent calls `search_tool_catalog` with contract-derived keywords/tags.
2. Agent fetches details using `get_tool_spec` for top candidates.
3. Runtime resolves dependencies and calls `load_tool_subset(tool_ids)`.
4. Deep Agent is instantiated with the reduced tool list.
5. If tool execution fails due to missing capability, agent re-searches and reloads an expanded subset.

### Initial Limits

- Default max loaded tools per node: `12`
- Hard max loaded tools per node: `20`
- Prefer narrower subsets for Seeder and Verifier; Simulator may require larger subsets for complex network contracts.

---

## LangGraph Workflow

### Integration Pattern: Invoke Deep Agent in Node

Each LangGraph node creates and invokes a Deep Agent. This gives full control over state transformation and contract I/O.

```python
from langgraph.graph import StateGraph, END
from deepagents import create_deep_agent
from langchain.chat_models import init_chat_model

# Define state
class PipelineState(TypedDict):
    run_id: str
    red_flag_text: str
    iteration: int
    max_iterations: int
    root_seed: int | None
    effective_seed: int
    seed_strategy: Literal["provided", "derived"]
    seed_version: str
    status: Literal["pending", "passed", "failed", "max_iterations"]

# ============================================================
# NODE FUNCTIONS - Each invokes a Deep Agent
# ============================================================

def specifier_node(state: PipelineState) -> PipelineState:
    """Specifier: Parse red flag → write contract schema"""
    agent = create_deep_agent(
        model=init_chat_model(get_model_name()),
        tools=[ask_user, parse_red_flag, extract_primitives, write_contract_schema],
        system_prompt=SPECIFIER_PROMPT
    )
    agent.invoke({
        "messages": [{
            "role": "user",
            "content": f"Parse this red flag and create contract schema.\n\nRed flag: {state['red_flag_text']}\nRun ID: {state['run_id']}"
        }]
    })
    # Contract written to: runtime/contracts/{run_id}/schema.json
    return state

def seeder_node(state: PipelineState) -> PipelineState:
    """Seeder: Read schema → select distributions → write seeded contract"""
    agent = create_deep_agent(
        model=init_chat_model(get_model_name()),
        tools=[read_contract_schema, select_distribution, attach_rationale,
               write_seeded_contract, read_feedback, adjust_distribution],
        system_prompt=SEEDER_PROMPT
    )

    # Build context based on iteration
    if state["iteration"] == 0:
        content = f"Read schema and create seeded contract.\nRun ID: {state['run_id']}"
    else:
        content = f"Read feedback and adjust distributions.\nRun ID: {state['run_id']}\nIteration: {state['iteration']}"

    agent.invoke({"messages": [{"role": "user", "content": content}]})
    # Contract written to: runtime/contracts/{run_id}/seeded.json
    return state

def simulator_node(state: PipelineState) -> PipelineState:
    """Simulator: Read seeded contract → generate transactions → write output"""
    candidate_tools = search_tool_catalog(query=state["red_flag_text"], tags=[], top_k=20)
    selected_tools = load_tool_subset([t["tool_id"] for t in candidate_tools[:12]])

    agent = create_deep_agent(
        model=init_chat_model(get_model_name()),
        tools=[read_seeded_contract, *selected_tools],
        system_prompt=SIMULATOR_PROMPT
    )
    agent.invoke({
        "messages": [{
            "role": "user",
            "content": f"Execute simulation from seeded contract.\nRun ID: {state['run_id']}"
        }]
    })
    # Output written to: runtime/contracts/{run_id}/output.json
    return state

def verifier_node(state: PipelineState) -> PipelineState:
    """Verifier: Read output → validate → write feedback or approve"""
    agent = create_deep_agent(
        model=init_chat_model(get_model_name()),
        tools=[read_output, read_seeded_contract, calculate_metrics,
               validate_constraints, evaluate_pass_fail, generate_feedback, write_feedback],
        system_prompt=VERIFIER_PROMPT
    )
    result = agent.invoke({
        "messages": [{
            "role": "user",
            "content": f"Validate simulation output.\nRun ID: {state['run_id']}"
        }]
    })

    # Extract status from agent output (parse final message)
    state["status"] = extract_status(result)
    state["iteration"] += 1
    return state

# ============================================================
# WORKFLOW GRAPH
# ============================================================

def should_iterate(state: PipelineState) -> str:
    if state["status"] == "passed":
        return END
    if state["iteration"] >= state["max_iterations"]:
        return END
    return "seeder"  # Loop back for refinement

workflow = StateGraph(PipelineState)
workflow.add_node("specifier", specifier_node)
workflow.add_node("seeder", seeder_node)
workflow.add_node("simulator", simulator_node)
workflow.add_node("verifier", verifier_node)

workflow.set_entry_point("specifier")
workflow.add_edge("specifier", "seeder")
workflow.add_edge("seeder", "simulator")
workflow.add_edge("simulator", "verifier")
workflow.add_conditional_edges("verifier", should_iterate)

app = workflow.compile()
```

### Why Invoke-in-Node Pattern?

| Benefit | Details |
|---------|---------|
| **State control** | Transform PipelineState before/after agent invocation |
| **File I/O** | Explicit contract read/write via agent tools |
| **Iteration context** | Pass iteration number to Seeder for feedback handling |
| **Human-in-the-loop** | Specifier's `ask_user` tool can trigger LangGraph interrupt |
| **Error handling** | Wrap agent.invoke() in try/catch per node |

---

## Project Structure

```
red_flag_simulations/
├── pyproject.toml
├── README.md
├── src/
│   ├── __init__.py
│   ├── agents/
│   │   ├── __init__.py
│   │   ├── specifier.py      # Specifier Deep Agent + tools
│   │   ├── seeder.py         # Seeder Deep Agent + tools
│   │   ├── tool_selector.py  # Tool Selector Sub-agent (invoked by Simulator)
│   │   ├── simulator.py      # Simulator Deep Agent + tools
│   │   └── verifier.py       # Verifier Deep Agent + tools
│   ├── prompts/
│   │   ├── __init__.py
│   │   ├── specifier.txt
│   │   ├── seeder.txt
│   │   ├── tool_selector.txt # Tool selection reasoning prompt
│   │   ├── simulator.txt
│   │   └── verifier.txt
│   ├── schemas/
│   │   ├── contract_schema.json
│   │   └── seeded_contract_schema.json
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── catalog.py        # Tool metadata catalog (search index)
│   │   ├── discovery.py      # search_tool_catalog, get_tool_spec, load_tool_subset
│   │   ├── registry.py       # LangChain tool registration + dependency resolution
│   │   ├── entities.py       # create_entities, create_accounts
│   │   ├── transactions.py   # create_transaction, apply_temporal_pattern
│   │   ├── networks.py       # create_network_topology
│   │   ├── distributions.py  # sample_distribution
│   │   ├── patterns.py       # normal + SAR pattern generators
│   │   ├── scheduling.py     # scheduling modes, burstiness, alert windows
│   │   ├── monitoring.py     # diameter/counter tracking
│   │   ├── validation.py     # validate_constraints
│   │   ├── seeding.py        # derive_effective_seed, derive_tool_seed
│   │   └── io.py             # read/write contract files
│   ├── workflow/
│   │   ├── __init__.py
│   │   ├── graph.py          # LangGraph workflow definition
│   │   └── state.py          # PipelineState definition
│   ├── ontology/
│   │   ├── __init__.py
│   │   └── constraints.py    # Ontology constraint definitions
│   └── config.py             # Model selection, paths, thresholds
├── runtime/
│   └── contracts/            # Runtime contract storage (gitignored)
├── tests/
│   ├── agents/
│   ├── golden/               # Golden dataset tests per agent
│   ├── tools/
│   └── workflow/
└── examples/
    └── structuring.py        # Example: run structuring red flag
```

---

## Model Configuration

```python
# src/config.py
import os
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI

def get_model(provider: str = None):
    provider = provider or os.getenv("AML_SIM_MODEL_PROVIDER", "anthropic")

    if provider == "anthropic":
        return ChatAnthropic(model="claude-sonnet-4-20250514")
    elif provider == "openai":
        return ChatOpenAI(model="gpt-4o")
    else:
        raise ValueError(f"Unknown provider: {provider}")
```

Set via environment variable:
```bash
export AML_SIM_MODEL_PROVIDER=anthropic  # or "openai"
```

---

## Implementation Phases

### Phase 1: Foundation

- [ ] Initialize project in this repository root (avoid creating nested project dirs)
- [ ] Add dependencies:
  ```bash
  uv add deepagents langgraph langchain langchain-anthropic langchain-openai
  uv add --dev pytest
  ```
- [ ] Create project structure (src/, tools/, agents/, workflow/)
- [ ] Add runtime artifact policy:
  - Create `runtime/contracts/` with per-run subdirectories
  - Add `runtime/` to `.gitignore`
- [ ] Define `PipelineState` in `src/workflow/state.py`
- [ ] Create basic workflow skeleton in `src/workflow/graph.py`

### Phase 2: Tools

- [ ] Implement `src/tools/catalog.py`:
  - Build metadata catalog for all exposed tools (core + AMLgentex + AMLSim).
  - Include tags, source, schemas, determinism, and dependencies.
  - Load metadata from static Python dicts or versioned JSON manifests.

- [ ] Implement `src/tools/discovery.py`:
  - `search_tool_catalog(query, tags, top_k)` - Retrieve ranked tool candidates.
  - `get_tool_spec(tool_id)` - Return signature + metadata + dependency info.
  - `load_tool_subset(tool_ids)` - Resolve dependencies and return tool callables.
  - Enforce subset limits (`default=12`, `max=20`).

- [ ] Implement `src/tools/seeding.py`:
  - `derive_effective_seed(root_seed, seeded_contract, run_id, iteration, seed_version)` - Deterministically derive simulation seed.
  - `derive_tool_seed(effective_seed, tool_id, call_index, seed_version)` - Deterministically derive per-tool/per-call sub-seed.
  - Define fallback behavior when `root_seed` is absent (`seed_strategy="derived"`), while preserving deterministic replay.

- [ ] Implement `src/tools/io.py`:
  - `read_contract(path)` - Read JSON contract from filesystem.
  - `write_contract(path, data)` - Write JSON contract to filesystem.
  - Constrain writes to `runtime/contracts/{run_id}/` for isolation.

- [ ] Implement core deterministic tools:
  - `src/tools/distributions.py`:
    - `sample_distribution(family, params, count, seed)`
    - Families: normal, lognormal, truncated_lognormal, uniform, exponential, poisson, truncated_normal
  - `src/tools/entities.py`:
    - `create_entities(specs)`, `create_accounts(entity_ids, specs)`
  - `src/tools/transactions.py`:
    - `create_transaction(...)`, `apply_temporal_pattern(txns, pattern, params)`
  - `src/tools/networks.py`:
    - `create_network_topology(type, params)` supporting funnel, fan_out, chain, hub_spoke, round_trip, bipartite
  - `src/tools/validation.py`:
    - `validate_constraints(data, ontology)`, `set_random_seed(seed)`

- [ ] Implement AMLgentex-derived tool wrappers (`src/tools/patterns.py`, `src/tools/scheduling.py`, `src/tools/distributions.py` as appropriate):
  - Spatial: scale-free degree generation, transaction graph generation, demographics assignment, ML-account selection.
  - Temporal: account behavior execution, pattern scheduler, duration sampling.
  - Patterns: normal (`single`, `fan_in`, `fan_out`, `forward`, `mutual`, `periodical`) and SAR (`fan_out`, `fan_in`, `cycle`, `bipartite`, `stack`, `scatter_gather`, `gather_scatter`, `random`).
  - Amount utilities: truncated sampling, balance caps, illicit-funds injection, spending probability.

- [ ] Implement AMLSim-derived tool wrappers (`src/tools/patterns.py`, `src/tools/scheduling.py`, `src/tools/monitoring.py`):
  - Scheduling: multimode scheduling (fixed/random/unordered/simultaneous), alert windows, decentralized start steps.
  - Pattern/topology: random-walk chains, stack 3-tier, bipartite homogeneous, adaptive periodical batching.
  - Amount mechanics: targeted amount and progressive margin deduction.
  - Monitoring/utilities: transaction counters, network diameter tracking, amount rounding.

- [ ] Expose all selected functions as LangChain tools:
  - Use consistent names, typed schemas, and deterministic behavior contracts.
  - Register tools in `src/tools/registry.py`.
  - Ensure each tool has metadata entry in `catalog.py`.

- [ ] Add Phase 2 tests:
  - Unit tests for each tool family (IO, distributions, entities, transactions, networks, patterns, scheduling, monitoring).
  - Discovery tests for `search_tool_catalog`, `get_tool_spec`, and dependency-resolved `load_tool_subset`.
  - Determinism tests: same effective seed + same inputs => identical outputs.
  - Seeding utility tests:
    - deterministic `derive_effective_seed` behavior,
    - deterministic `derive_tool_seed` behavior,
    - replay invariance with same `root_seed`,
    - compatibility path when `root_seed` is absent.

### Phase 3: Agents

- [ ] Implement `src/agents/specifier.py`:
  - Create Deep Agent with tools: ask_user, parse_red_flag, extract_primitives, write_contract_schema
  - System prompt from `src/prompts/specifier.txt` (sourced from [[red_flag_specifier_agent]])
  - Human-in-the-loop via LangGraph interrupt

- [ ] Implement `src/agents/seeder.py`:
  - Create Deep Agent with tools: read_contract_schema, select_distribution, attach_rationale, write_seeded_contract, read_feedback, adjust_distribution
  - System prompt from `src/prompts/seeder.txt` (sourced from [[red_flag_seeder_agent]])

- [ ] Implement `src/agents/tool_selector.py`:
  - Create sub-agent for tool selection (invoked by Simulator)
  - Tools: `search_tool_catalog`, `get_tool_spec`, `get_red_flag_hints`
  - System prompt from `src/prompts/tool_selector.txt`
  - Input: red_flag + contract_schema + seeded_contract
  - Output: `tool_selection` (selected_tool_ids, execution_hints, rationale)
  - Use lighter model (e.g., claude-haiku) for cost efficiency

- [ ] Implement `src/agents/simulator.py`:
  - Create Deep Agent that invokes Tool Selector sub-agent as first action
  - Load tool subset based on Tool Selector output via `load_tool_subset()`
  - Execute simulation using only selected tools
  - System prompt from `src/prompts/simulator.txt` (sourced from [[red_flag_simulator_agent]])

- [ ] Implement `src/agents/verifier.py`:
  - Create Deep Agent with validation tools
  - System prompt from `src/prompts/verifier.txt` (sourced from [[red_flag_verifier_agent]])

### Phase 4: Workflow

- [ ] Wire up LangGraph workflow in `src/workflow/graph.py`
- [ ] Implement iteration loop (Verifier → Seeder conditional edge)
- [ ] Add human-in-the-loop interrupt handling for Specifier
- [ ] Create `examples/structuring.py` - end-to-end test with structuring red flag

### Phase 5: Testing

- [ ] Unit tests for each tool in `tests/tools/`
- [ ] Integration tests for each agent in `tests/agents/`
- [ ] End-to-end test for full pipeline in `tests/workflow/`
- [ ] Reproducibility test: same root/effective seed + same tool plan → same output

- [ ] **Agent golden dataset tests** in `tests/golden/`:
  - [ ] Create golden dataset structure:
    ```
    tests/golden/
    ├── specifier/
    │   ├── inputs/          # Red flag descriptions
    │   └── expected/        # Expected contract schemas
    ├── seeder/
    │   ├── inputs/          # Contract schemas
    │   └── expected/        # Expected seeded contracts
    ├── tool_selector/
    │   ├── inputs/          # Red flag + contract schema + seeded contract
    │   └── expected/        # Expected tool selections
    ├── simulator/
    │   ├── inputs/          # Seeded contracts with fixed seeds
    │   └── expected/        # Expected transaction outputs
    └── verifier/
        ├── inputs/          # Simulator outputs + contracts
        └── expected/        # Expected validation results
    ```
  - [ ] Populate golden datasets (10-15 cases per agent):
    - Structuring (cash deposits under threshold)
    - Layering (multi-hop fund movement)
    - Fan-out / fan-in patterns
    - Cycle / round-trip patterns
    - Bipartite / stack typologies
  - [ ] Implement golden test harness:
    - Tool Selector tests: set assertions (must_include, should_include_one_of)
    - Simulator tests: exact-match assertions (deterministic with seed)
    - LLM-based agent tests: semantic assertions (e.g., "contains Transaction primitive", "distribution family matches truncated_*")
    - Optional: LLM response stubs for fully deterministic replay
  - [ ] Add CI regression job for golden dataset validation

---

## Verification Checklist

After implementation:

1. [ ] Run `structuring` red flag end-to-end
2. [ ] Verify contracts are written to `runtime/contracts/{run_id}/`
3. [ ] Confirm iteration loop works (Verifier feedback → Seeder adjustment)
4. [ ] Test with Claude (`AML_SIM_MODEL_PROVIDER=anthropic`)
5. [ ] Test with GPT-4o (`AML_SIM_MODEL_PROVIDER=openai`)
6. [ ] Verify reproducibility: same root/effective seed + same contract/tool plan → same outputs
7. [ ] Verify tool discovery + subset loading (agent selects relevant tools, not full catalog)

---

## Decisions

| Question | Decision |
|----------|----------|
| Framework | LangChain Deep Agents |
| Orchestration | LangGraph workflow |
| Agent integration | Invoke-in-node pattern |
| Communication | File-based (JSON contracts) |
| Models | Claude and GPT-4o via config |
| Test framework | pytest |

---

## References

- [[red_flag_specifier_agent]] - Specifier agent design and system prompt
- [[red_flag_seeder_agent]] - Seeder agent design and system prompt
- [[red_flag_simulator_agent]] - Simulator agent design and system prompt
- [[red_flag_verifier_agent]] - Verifier agent design and system prompt
- [[simulation_ontology]] - Domain constraints and tool mapping
- [[simulation_techniques]] - Distribution families reference
- [[amlgentex_sim_techniques]] - AMLgentex-derived spatial/temporal/pattern tool catalog
- [[amlsim_sim_techniques]] - AMLSim-unique scheduling/pattern/monitoring tool catalog
- [[agentic_system_design]] - Overall system architecture
