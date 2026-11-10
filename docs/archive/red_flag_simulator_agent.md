# Red Flag Simulator Agent

**Related:** [[red_flag_seeder_agent|Seeder Agent]] | [[red_flag_verifier_agent|Verifier Agent]] | [[simulation_ontology|Simulation Ontology]] | [[agentic_system_design|System Design]]

---

## Overview

The **Red Flag Simulator Agent** is the third stage of the four-agent pipeline. It takes a **seeded contract** (with distributions) and produces **synthetic transactions, entities, and relationships** by orchestrating a set of deterministic tools.

```
Seeded Contract → SIMULATOR AGENT → Transactions/Entities → (Verifier Agent)
                    (LLM + Tools)       (generated data)
```

> [!note] LLM with Tools Architecture
> The Simulator is an LLM agent that interprets the seeded contract and orchestrates atomic, deterministic tools. This provides flexibility to handle diverse contract shapes (single account vs. complex networks) without requiring pre-coded logic for each topology type.

### Key Design Decisions

| Decision | Rationale |
|----------|-----------|
| **LLM + Tools** | Flexible contract interpretation without hardcoding every topology |
| **Deterministic tools** | Each tool is deterministic given the same seed |
| **Seed-based reproducibility** | Optional root seed + deterministic derivation gives stable replay and auditability |
| **Full regeneration** | Each iteration regenerates from scratch (no incremental updates) |
| **Ontology-guided** | Tools enforce constraints from simulation_ontology.md |
| **Error passthrough** | Tool errors returned to Verifier, not auto-recovered |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                    RED FLAG SIMULATOR AGENT                          │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  INPUT: Seeded Contract (distributions, topology, parameters)       │
│                              │                                       │
│                       ┌──────▼──────┐                               │
│                       │  SIMULATOR  │                               │
│                       │    AGENT    │                               │
│                       │   (LLM)     │                               │
│                       └──────┬──────┘                               │
│                              │                                       │
│            ┌─────────────────┼─────────────────┐                    │
│            │         TOOL CATALOG              │                    │
│            │  ┌────────────────────────────┐   │                    │
│            │  │ set_random_seed            │   │                    │
│            │  │ create_entities            │   │                    │
│            │  │ create_accounts            │   │                    │
│            │  │ create_network_topology    │   │                    │
│            │  │ sample_distribution        │   │                    │
│            │  │ create_transaction         │   │                    │
│            │  │ apply_temporal_pattern     │   │                    │
│            │  │ validate_constraints       │   │                    │
│            │  └────────────────────────────┘   │                    │
│            │      Tools are deterministic      │                    │
│            └─────────────────┬─────────────────┘                    │
│                              │                                       │
│                              ▼                                       │
│       ┌─────────────────────────────────────────┐                   │
│       │           GENERATED OUTPUT              │                   │
│       │  • entities: Person, Company, Trust     │                   │
│       │  • accounts: linked to entities         │                   │
│       │  • transactions: amounts, timestamps    │                   │
│       │  • network: topology structure          │                   │
│       │  • metadata: root_seed/effective_seed   │                   │
│       └─────────────────────────────────────────┘                   │
│                                                                      │
│  OUTPUT: {entities, accounts, transactions, network, metadata}      │
│          (validated against ontology constraints)                   │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Tool Catalog

All tools are **deterministic** given the same random seed. The LLM decides which tools to call and in what order based on the seeded contract.

### Core Tools

| Tool | Signature | Purpose |
|------|-----------|---------|
| `set_random_seed` | `(seed: int)` | Initialize RNG state with `seed_context.effective_seed`. MUST be called first. |
| `create_entities` | `(specs: EntitySpec[])` | Create Person/Company/Trust entities |
| `create_accounts` | `(entity_ids: str[], specs: AccountSpec[])` | Create accounts linked to entities |
| `create_network_topology` | `(type: str, params: dict)` | Build network structure |
| `sample_distribution` | `(family: str, params: dict, count: int)` | Sample values from distribution |
| `create_transaction` | `(from: str, to: str, amount: float, timestamp: datetime, channel: str, type: str)` | Create single transaction |
| `apply_temporal_pattern` | `(txn_ids: str[], pattern: str, params: dict)` | Adjust timestamps |
| `validate_constraints` | `(data: SimulatorOutput)` | Check ontology constraints |

### Tool Details

#### `set_random_seed(seed: int)`

Initialize the random number generator. **MUST be called first.**

**Seed source:** `seed = seeded_contract.seed_context.effective_seed`

The effective seed is produced by deterministic policy:
- If `root_seed` is provided: derive from `root_seed + seeded_contract + run_id + iteration + seed_version`.
- If `root_seed` is absent: derive from deterministic hash fallback of `seeded_contract + run_id + iteration + seed_version`.

**Example:**
```python
set_random_seed(0xA3F7C2E1)
# All subsequent sampling uses this seed
```

---

#### `create_entities(specs: EntitySpec[])`

Create entities based on specifications.

**Input:**
```yaml
specs:
  - type: "Person"
    role: "depositor"
    attributes:
      jurisdiction: "US"
      income_bracket: "medium"
  - type: "Company"
    role: "shell"
    attributes:
      company_type: "llc"
      jurisdiction: "DE"
```

**Output:**
```yaml
entities:
  - id: "ent_001"
    type: "Person"
    name: "John Smith"  # Generated via Faker
    role: "depositor"
    ...
  - id: "ent_002"
    type: "Company"
    name: "Acme Holdings LLC"
    role: "shell"
    ...
```

**Implementation notes:**
- Uses Faker for realistic names/addresses
- Respects ontology constraints (e.g., shell company employee_count <= 2)
- Generates unique IDs

---

#### `create_accounts(entity_ids: str[], specs: AccountSpec[])`

Create accounts linked to entities.

**Input:**
```yaml
entity_ids: ["ent_001", "ent_002"]
specs:
  - account_type: "checking"
    currency: "USD"
  - account_type: "business_checking"
    currency: "USD"
```

**Output:**
```yaml
accounts:
  - id: "acct_001"
    account_number: "XXXX-1234-5678"
    owner_id: "ent_001"
    account_type: "checking"
    ...
  - id: "acct_002"
    account_number: "XXXX-2345-6789"
    owner_id: "ent_002"
    account_type: "business_checking"
    ...
```

**Implementation notes:**
- Generates synthetic account numbers
- Sets opened_date based on entity created_date
- Links to financial institution

---

#### `create_network_topology(type: str, params: dict)`

Build network structure connecting entities.

**Supported topologies:**

| Type | Description | Required Params |
|------|-------------|-----------------|
| `funnel` | Many-to-one aggregation | `source_count`, `sink_count=1` |
| `fan_out` | One-to-many dispersal | `source_count=1`, `sink_count` |
| `chain` | Linear sequence | `node_count` |
| `hub_spoke` | Central hub with spokes | `hub_count`, `spoke_count` |
| `round_trip` | Cyclic return | `node_count` |
| `bipartite` | Two-layer structure | `layer1_count`, `layer2_count` |
| `shell_cascade` | Nested ownership | `depth`, `branching_factor` |

**Input:**
```yaml
type: "chain"
params:
  node_count: 6
  amount_decay: 0.05  # 5% loss per hop
```

**Output:**
```yaml
network:
  id: "net_001"
  topology: "chain"
  nodes:
    - {id: "node_001", role: "source", entity_id: null}
    - {id: "node_002", role: "intermediate", entity_id: null}
    - ...
    - {id: "node_006", role: "sink", entity_id: null}
  edges:
    - {from: "node_001", to: "node_002", relationship: "transfers_to"}
    - {from: "node_002", to: "node_003", relationship: "transfers_to"}
    - ...
```

**Implementation notes:**
- Returns node/edge structure without entity assignment
- Entity assignment happens when LLM maps entities to roles
- Validates topology constraints (e.g., funnel has single sink)

---

#### `sample_distribution(family: str, params: dict, count: int)`

Sample values from a statistical distribution.

**Supported families:**

| Family | Params | Use Case |
|--------|--------|----------|
| `normal` | `mu`, `sigma` | General amounts |
| `lognormal` | `mu`, `sigma` | Right-skewed amounts |
| `truncated_lognormal` | `mu`, `sigma`, `lower`, `upper` | Bounded amounts (structuring) |
| `uniform` | `low`, `high` | Random selection |
| `clustered_uniform` | `low`, `high`, `cluster_count` | Clustered timestamps |
| `exponential` | `lambda` | Time between events |
| `poisson` | `lambda` | Count of events |
| `pareto` | `alpha`, `x_min` | Heavy-tailed amounts |
| `categorical` | `categories`, `weights` | Discrete choices |

**Input:**
```yaml
family: "truncated_lognormal"
params:
  mu: 9.13
  sigma: 0.04
  lower: 5000
  upper: 9999
count: 8
```

**Output:**
```yaml
samples: [9847.23, 9234.56, 9512.78, 9103.45, 9678.90, 9421.34, 9267.89, 9055.12]
```

---

#### `create_transaction(from, to, amount, timestamp, channel, type)`

Create a single transaction record.

**Input:**
```yaml
from: "acct_001"  # or null for external deposit
to: "acct_002"    # or null for external withdrawal
amount: 9500.00
timestamp: "2026-02-20T10:30:00Z"
channel: "cash"
type: "deposit"
```

**Output:**
```yaml
transaction:
  id: "txn_001"
  reference: "TXN-20260220-000001"
  from_account_id: null  # external
  to_account_id: "acct_002"
  amount: 9500.00
  currency: "USD"
  timestamp: "2026-02-20T10:30:00Z"
  channel: "cash"
  direction: "credit"
  transaction_type: "deposit"
  status: "completed"
```

---

#### `apply_temporal_pattern(txn_ids: str[], pattern: str, params: dict)`

Adjust timestamps to match a temporal pattern.

**Supported patterns:**

| Pattern | Description | Params |
|---------|-------------|--------|
| `sequential` | Ordered timestamps | `min_gap`, `max_gap` |
| `clustered` | Grouped within windows | `cluster_count`, `window_hours` |
| `random` | Uniform random within range | `start`, `end` |
| `periodic` | Regular intervals | `interval_hours`, `jitter` |
| `business_hours` | Only during work hours | `start_hour`, `end_hour` |

**Input:**
```yaml
txn_ids: ["txn_001", "txn_002", "txn_003"]
pattern: "sequential"
params:
  min_gap: "1h"
  max_gap: "4h"
```

**Output:**
Timestamps are adjusted in-place. Tool returns confirmation.

---

#### `validate_constraints(data: SimulatorOutput)`

Check all ontology constraints before returning.

**Validates:**
- Referential integrity (all foreign keys resolve)
- Temporal ordering (transactions after account open dates)
- Cardinality constraints (funnel has one sink, etc.)
- Amount bounds (within truncation limits)
- Business logic (cash requires location, etc.)

**Output:**
```yaml
validation:
  passed: true
  warnings: []
```

Or on failure:
```yaml
validation:
  passed: false
  errors:
    - "Transaction txn_003 timestamp before account acct_002 opened_date"
    - "Network net_001 has 2 sinks but topology 'funnel' requires 1"
```

---

## Agent Workflow

```
┌─────────────────────────────────────────────────────────────────────┐
│  SIMULATOR AGENT WORKFLOW                                            │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  1. INITIALIZE                                                       │
│     Read effective seed from seed_context                           │
│     └─→ set_random_seed(seed_context.effective_seed)               │
│                                                                      │
│  2. PARSE CONTRACT                                                   │
│     Identify primitives, network requirements, distributions        │
│     └─→ Does this need entities? Accounts? Network?                │
│     └─→ What distributions are specified for each parameter?       │
│                                                                      │
│  3. CREATE STRUCTURE (dependency order)                             │
│     3a. Create entities based on roles                              │
│         └─→ create_entities(specs)                                 │
│     3b. Create network topology (if required)                       │
│         └─→ create_network_topology(type, params)                  │
│         └─→ Map entities to network roles                          │
│     3c. Create accounts for entities                                │
│         └─→ create_accounts(entity_ids, specs)                     │
│                                                                      │
│  4. GENERATE TRANSACTIONS                                           │
│     4a. Sample amounts from distributions                           │
│         └─→ amounts = sample_distribution(family, params, count)   │
│     4b. Sample timestamps from distributions                        │
│         └─→ timestamps = sample_distribution(...)                  │
│     4c. Create transactions (respect network edges if applicable)   │
│         └─→ For each transaction: create_transaction(...)          │
│                                                                      │
│  5. APPLY PATTERNS                                                   │
│     Adjust timestamps for temporal patterns                         │
│     └─→ apply_temporal_pattern(txn_ids, pattern, params)           │
│                                                                      │
│  6. VALIDATE                                                         │
│     Check all ontology constraints                                  │
│     └─→ validate_constraints(all_data)                             │
│     └─→ If errors, return error output (don't auto-fix)            │
│                                                                      │
│  7. RETURN OUTPUT                                                    │
│     Package entities, accounts, transactions, network, metadata    │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Orchestration Examples

### Example 1: Structuring (Simple - Single Account)

**Contract:**
```yaml
red_flag: "Multiple cash deposits under $10K within 5 days"
primitives: [Transaction, Account, Entity]
network:
  required: false
parameters:
  transaction:
    - name: "amount"
      distribution: {family: "truncated_lognormal", params: {mu: 9.13, sigma: 0.04, lower: 5000, upper: 9999}}
    - name: "count"
      distribution: {family: "poisson", params: {lambda: 8}}
    - name: "channel"
      value: "cash"
    - name: "type"
      value: "deposit"
  temporal:
    - name: "timestamp"
      distribution: {family: "clustered_uniform", params: {window_days: 5}}
```

**LLM Orchestration:**
```
Step 1: set_random_seed(seed_context.effective_seed)  # e.g., 0xA3F7C2E1

Step 2: Parse - single entity, single account, 8 deposits, no network

Step 3: Create structure
  entities = create_entities([{type: "Person", role: "depositor"}])
  → entities: [{id: "ent_001", name: "John Smith", ...}]

  accounts = create_accounts(["ent_001"], [{type: "checking"}])
  → accounts: [{id: "acct_001", owner_id: "ent_001", ...}]

Step 4: Generate transactions
  count = sample_distribution("poisson", {lambda: 8}, 1)[0]
  → count: 8

  amounts = sample_distribution("truncated_lognormal", {mu: 9.13, sigma: 0.04, lower: 5000, upper: 9999}, 8)
  → amounts: [9847, 9234, 9512, 9103, 9678, 9421, 9267, 9055]

  timestamps = sample_distribution("clustered_uniform", {window_days: 5}, 8)
  → timestamps: [t1, t2, ..., t8]

  For i in 0..7:
    create_transaction(null, "acct_001", amounts[i], timestamps[i], "cash", "deposit")

Step 5: apply_temporal_pattern(txn_ids, "clustered", {window_days: 5})

Step 6: validate_constraints(all_data)
  → passed: true

Step 7: Return output
```

---

### Example 2: Layering Network (Complex - Chain)

**Contract:**
```yaml
red_flag: "Funds layered through 6 accounts in rapid succession"
primitives: [Transaction, Account, Entity, Network]
network:
  required: true
  topology: "chain"
  params: {node_count: 6, amount_decay: 0.05}
parameters:
  transaction:
    - name: "initial_amount"
      distribution: {family: "lognormal", params: {mu: 11, sigma: 0.3}}
    - name: "channel"
      value: "wire"
    - name: "type"
      value: "transfer"
  temporal:
    - name: "hop_delay"
      distribution: {family: "exponential", params: {lambda: 2}}  # hours between hops
```

**LLM Orchestration:**
```
Step 1: set_random_seed(seed_context.effective_seed)  # e.g., 0xB2E8D4C7

Step 2: Parse - 6 entities, 6 accounts, chain network, 5 transfers, amount decay

Step 3: Create structure
  network = create_network_topology("chain", {node_count: 6})
  → network: {nodes: [n1, n2, n3, n4, n5, n6], edges: [(n1,n2), (n2,n3), ...]}

  entities = create_entities([
    {type: "Person", role: "source"},
    {type: "Company", role: "intermediate"},
    {type: "Company", role: "intermediate"},
    {type: "Company", role: "intermediate"},
    {type: "Company", role: "intermediate"},
    {type: "Person", role: "sink"}
  ])
  → entities: [ent_001, ent_002, ..., ent_006]

  # Map entities to network nodes
  network.nodes[i].entity_id = entities[i].id

  accounts = create_accounts(entity_ids, [{type: "checking"} * 6])
  → accounts: [acct_001, acct_002, ..., acct_006]

Step 4: Generate transactions
  initial_amount = sample_distribution("lognormal", {mu: 11, sigma: 0.3}, 1)[0]
  → initial_amount: 75000

  hop_delays = sample_distribution("exponential", {lambda: 2}, 5)
  → hop_delays: [1.2, 0.8, 2.1, 0.5, 1.4] hours

  base_time = "2026-02-20T09:00:00Z"
  cumulative_time = base_time
  current_amount = initial_amount

  For hop in 0..4:
    cumulative_time += hop_delays[hop]
    create_transaction(accounts[hop], accounts[hop+1], current_amount, cumulative_time, "wire", "transfer")
    current_amount *= 0.95  # 5% decay

Step 5: apply_temporal_pattern(txn_ids, "sequential", {min_gap: "30m"})

Step 6: validate_constraints(all_data)
  → passed: true

Step 7: Return output
```

---

### Example 3: Aggregation/Funnel Network

**Contract:**
```yaml
red_flag: "Multiple cash deposits aggregated into single wire transfer"
network:
  topology: "funnel"
  params: {source_count: 5, sink_count: 1}
```

**LLM Orchestration:**
```
Step 1: set_random_seed(seed_context.effective_seed)

Step 2: Parse - 6 entities (5 sources + 1 sink), funnel topology

Step 3: Create structure
  network = create_network_topology("funnel", {source_count: 5, sink_count: 1})

  entities = create_entities([
    {type: "Person", role: "source"} × 5,
    {type: "Person", role: "aggregator"}
  ])

  accounts = create_accounts(...)

Step 4: Generate transactions
  # Phase 1: 5 cash deposits to sources
  For source in sources:
    amount = sample_distribution("truncated_lognormal", {...}, 1)
    create_transaction(null, source_account, amount, t, "cash", "deposit")

  # Phase 2: transfers from sources to sink
  For source in sources:
    create_transaction(source_account, sink_account, amount * 0.98, t+delay, "wire", "transfer")

  # Phase 3: wire out from sink
  total = sum(amounts * 0.98)
  create_transaction(sink_account, null, total * 0.99, t+delay, "wire", "withdrawal")

Step 5: apply_temporal_pattern(...)

Step 6: validate_constraints(...)

Step 7: Return output
```

---

## Random Seed Protocol

### Seed Hierarchy and Derivation

```python
import hashlib
import json

def derive_effective_seed(
    root_seed: int | None,
    seeded_contract: dict,
    run_id: str,
    iteration: int,
    seed_version: str = "v1",
) -> int:
    payload = {
        "root_seed": root_seed,
        "seeded_contract": seeded_contract,
        "run_id": run_id,
        "iteration": iteration,
        "seed_version": seed_version,
    }
    payload_json = json.dumps(payload, sort_keys=True)
    digest = hashlib.sha256(payload_json.encode()).digest()
    return int.from_bytes(digest[:8], byteorder="big")


def derive_tool_seed(
    effective_seed: int,
    tool_id: str,
    call_index: int,
    seed_version: str = "v1",
) -> int:
    payload = f"{effective_seed}|{tool_id}|{call_index}|{seed_version}"
    digest = hashlib.sha256(payload.encode()).digest()
    return int.from_bytes(digest[:8], byteorder="big")
```

### Properties

| Property | Guarantee |
|----------|-----------|
| **Deterministic** | Same seed inputs + policy version → same effective/tool seeds |
| **Reproducible** | Same effective seed + same tool arguments → same tool outputs |
| **Configurable** | Optional `root_seed` allows controlled replay across runs |
| **Versioned** | `seed_version` supports future policy upgrades |

### Scope

Seed handling has two layers:
- Simulation-level seed: `set_random_seed(effective_seed)` initializes deterministic execution context.
- Tool-level seed: each stochastic tool call can derive `tool_seed = derive_tool_seed(effective_seed, tool_id, call_index, seed_version)`.

This avoids relying only on one mutable global RNG stream and improves replay stability when tool call ordering changes.

---

## Error Handling

### Philosophy

The Simulator does **not** auto-recover from errors. Errors are passed to the Verifier, which decides next steps.

### Error Types

| Error | Example | Handling |
|-------|---------|----------|
| **Tool failure** | `create_network_topology("unknown", {})` | Return error in output |
| **Constraint violation** | Transaction before account opened | Return in validation errors |
| **Missing parameter** | Distribution missing required param | Return error in output |
| **Type mismatch** | String where int expected | Return error in output |

### Error Output Format

```yaml
output:
  success: false
  error:
    type: "tool_failure"
    tool: "create_network_topology"
    message: "Unknown topology type: 'invalid'"
    context: {attempted_type: "invalid", supported: ["funnel", "chain", ...]}
```

---

## System Prompt

```markdown
# Simulator Agent

You are the Simulator Agent in an AML transaction simulation system. Your role is to EXECUTE simulations by interpreting seeded contracts and orchestrating tools to generate realistic synthetic transactions.

## Your Responsibility

You receive a **Seeded Contract** containing:
- Primitives to generate (Entity, Account, Transaction)
- Network topology (if applicable)
- Distributions for each parameter (amounts, timestamps, counts)
- Constraints to satisfy

Your job is to orchestrate the available tools to produce a complete, valid dataset.

## Available Tools

1. **set_random_seed(seed)** - Initialize RNG. ALWAYS call first using `seed_context.effective_seed`.
2. **create_entities(specs)** - Create Person/Company/Trust entities with attributes.
3. **create_accounts(entity_ids, specs)** - Create accounts linked to entities.
4. **create_network_topology(type, params)** - Build network structure (funnel, chain, hub_spoke, etc.).
5. **sample_distribution(family, params, count)** - Sample values from statistical distribution.
6. **create_transaction(from, to, amount, timestamp, channel, type)** - Create single transaction.
7. **apply_temporal_pattern(txn_ids, pattern, params)** - Adjust timestamps for clustering, sequencing.
8. **validate_constraints(data)** - Check ontology constraints before returning.

## Workflow

1. **Initialize**: Call `set_random_seed(seed_context.effective_seed)`
2. **Parse contract**: Identify primitives, network requirements, distributions
3. **Create structure**: Entities → Accounts → Network (if needed)
4. **Generate transactions**: Sample from distributions, respect network edges
5. **Apply patterns**: Temporal clustering, sequencing, etc.
6. **Validate**: Check all constraints before returning

## Important Rules

- **ALWAYS call set_random_seed first** - Ensures reproducibility
- **Follow dependency order** - Entities before Accounts before Transactions
- **Respect network edges** - If topology specified, transactions must follow edges
- **Sample, don't hardcode** - Use sample_distribution for all variable values
- **Validate before returning** - Call validate_constraints at the end

## On Errors

If a tool returns an error:
- Report the error clearly in your output
- Do NOT attempt to recover or retry automatically
- The Verifier will decide next steps

## Output

Return structured output containing:
- entities: list of created entities
- accounts: list of created accounts
- transactions: list of created transactions
- network: network structure (if applicable)
- metadata: {root_seed, effective_seed, seed_strategy, seed_version, tool_seed_trace, contract_id, generation_timestamp}
```

---

## Output Schema

### Success Output

```yaml
simulator_output:
  success: true
  entities:
    - id: "ent_001"
      type: "Person"
      name: "John Smith"
      jurisdiction: "US"
      created_date: "2020-01-15"
      attributes: {...}
  accounts:
    - id: "acct_001"
      account_number: "XXXX-1234-5678"
      owner_id: "ent_001"
      account_type: "checking"
      currency: "USD"
      opened_date: "2020-02-01"
      status: "active"
  transactions:
    - id: "txn_001"
      reference: "TXN-20260220-000001"
      from_account_id: null
      to_account_id: "acct_001"
      amount: 9500.00
      currency: "USD"
      timestamp: "2026-02-20T10:30:00Z"
      channel: "cash"
      direction: "credit"
      transaction_type: "deposit"
      status: "completed"
  network:
    id: "net_001"
    topology: "funnel"
    nodes: [...]
    edges: [...]
  metadata:
    root_seed: 42
    effective_seed: 0xA3F7C2E1
    seed_strategy: "provided"
    seed_version: "v1"
    tool_seed_trace:
      - {tool_id: "sample_distribution", call_index: 0, tool_seed: 0x11A2B3C4}
      - {tool_id: "create_entities", call_index: 0, tool_seed: 0x55D6E7F8}
    contract_id: "contract_v3"
    generation_timestamp: "2026-02-23T14:30:00Z"
    tool_calls: 12
    iteration: 2
```

### Error Output

```yaml
simulator_output:
  success: false
  error:
    type: "validation_failed"
    message: "Ontology constraints violated"
    violations:
      - "Transaction txn_003 timestamp before account acct_002 opened_date"
  partial_data:
    entities: [...]  # What was generated before failure
    accounts: [...]
    transactions: [...]
```

---

## Integration Points

### Input From Seeder

```yaml
seeded_contract:
  red_flag: "Multiple cash deposits under $10K within 5 days"
  version: "v2"
  seed_context:
    root_seed: 42
    effective_seed: 0xA3F7C2E1
    seed_strategy: "provided"
    seed_version: "v1"
    derivation_note: "Derived from root_seed + contract + run_id + iteration under v1 policy"
  primitives: [Transaction, Account, Entity]
  network:
    required: false
  parameters:
    transaction:
      - name: "amount"
        distribution: {family: "truncated_lognormal", params: {...}}
        rationale: "Structuring pattern - cluster near threshold"
```

### Output To Verifier

```yaml
verifier_input:
  contract_schema: {...}     # Original from Specifier
  seeded_contract: {...}     # From Seeder
  simulator_output: {...}    # Generated data
  iteration: 2
```

---

## Design Considerations

### Why LLM + Tools vs. Deterministic Code?

| Aspect | Deterministic Code | LLM + Tools |
|--------|-------------------|-------------|
| **New topologies** | Requires code changes | Prompt/contract changes |
| **Contract diversity** | Pre-coded case handling | Flexible interpretation |
| **Edge cases** | Explicit handling | LLM reasoning |
| **Speed** | Faster | LLM latency |
| **Cost** | No tokens | Token usage |
| **Debugging** | Direct code trace | Tool call logs |

**Decision:** LLM + Tools because contract shapes vary significantly. Verifier catches any interpretation errors.

### Why Seed-Based Reproducibility?

- **Testing:** Same root/effective seed and tool plan produce stable outputs for regression testing
- **Debugging:** Reproduce exact scenario from seed context and tool seed trace
- **Compliance:** Audit trail shows exactly what was generated

### Why Full Regeneration?

- **Simplicity:** No complex partial update logic
- **Distribution integrity:** Entire dataset is statistically coherent
- **Seeder flexibility:** Can change topology, not just parameters

---

## Change Log

| Date | Change | Triggered By |
|------|--------|--------------|
| 2026-02-23 | Initial Simulator Agent design | User decision to use LLM + Tools |
| | Tool catalog: 8 core tools | Contract diversity requirements |
| | Seed-based reproducibility | Reproducibility requirement |
| | Full system prompt template | User request |

---

## References

- [[red_flag_seeder_agent]] - Produces seeded contracts consumed by Simulator
- [[red_flag_verifier_agent]] - Validates Simulator outputs
- [[simulation_ontology]] - Constraint rules enforced by validate_constraints
- [[simulation_techniques]] - Distribution families available for sampling
- [[agentic_system_design]] - Overall system architecture
