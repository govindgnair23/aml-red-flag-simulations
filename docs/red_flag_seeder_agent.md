# Red Flag Seeder Agent

**Related:** [[red_flag_specifier_agent|Specifier Agent]] | [[red_flag_simulator_agent|Simulator Agent]] | [[red_flag_verifier_agent|Verifier Agent]] | [[simulation_techniques|Simulation Techniques]] | [[agentic_system_design|System Design]]

---

## Overview

The **Seeder Agent** is the second stage of the four-agent pipeline. It transforms **contract schemas** (from the Specifier Agent) into **seeded contracts** ready for downstream simulation and validation.

```
Contract Schema → SEEDER AGENT → Seeded Contract
   (structure)                      (distributions + values)
```

### Key Design Decisions

| Decision | Rationale |
|----------|-----------|
| **Fully autonomous** | No user interaction for known techniques |
| **Technique-first** | Selects from simulation_techniques.md based on parameter semantics |
| **Gap detection** | Proposes new techniques when encountering unknowns |
| **Rationale tracking** | Every distribution choice includes explanation |
| **Domain-informed** | Leverages AML domain knowledge for realistic seeding |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                    RED FLAG SEEDER AGENT                             │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  INPUT: Contract Schema from Specifier                              │
│         {primitives, parameters, constraints, semantics}            │
│                                                                      │
│         ┌────────────────────────────────────────────┐              │
│         │        SIMULATION TECHNIQUES               │              │
│         │  ┌──────────────────────────────────────┐  │              │
│         │  │ Distribution Families                │  │              │
│         │  │ Sampling Patterns                    │  │              │
│         │  │ Network Topologies                   │  │              │
│         │  │ Paper References                     │  │              │
│         │  └──────────────────────────────────────┘  │              │
│         │         Seeder reads and selects           │              │
│         └────────────────────────────────────────────┘              │
│                           │                                          │
│                    ┌──────▼──────┐                                  │
│                    │   SEEDER    │                                  │
│                    │    AGENT    │                                  │
│                    └──────┬──────┘                                  │
│                           │                                          │
│                           ▼                                          │
│  OUTPUT: Seeded Contract                                            │
│          {distributions, parameters, rationales}                    │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Agent Workflow

```
┌─────────────────────────────────────────────────────────────────────┐
│  SEEDER AGENT WORKFLOW (Fully Autonomous)                            │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  INPUT: Contract Schema from Specifier                              │
│                                                                      │
│  1. LOAD TECHNIQUES                                                  │
│     Read simulation_techniques.md for available methods             │
│     └─→ Distribution families (lognormal, Poisson, Pareto, etc.)   │
│     └─→ Sampling patterns (structuring, layering, smurfing)        │
│     └─→ Network topologies (funnel, chain, hub-spoke, etc.)        │
│     └─→ Domain heuristics (threshold behavior, timing patterns)    │
│                                                                      │
│  2. ANALYZE PARAMETERS                                               │
│     For each parameter in contract schema:                          │
│     └─→ Identify semantic type (amount, count, timing, network)    │
│     └─→ Note constraints (threshold, window, range, cardinality)   │
│     └─→ Identify relationships between parameters                  │
│                                                                      │
│  3. DETECT GAPS (if any)                                             │
│     Check if parameter semantics match known techniques             │
│     └─→ If gap found → go to PROPOSE TECHNIQUE step                │
│     └─→ If no gap → continue to SELECT                             │
│                                                                      │
│  4. SELECT TECHNIQUES                                                │
│     Choose appropriate technique for each parameter:                │
│     └─→ Amounts near threshold → truncated_lognormal               │
│     └─→ Transaction counts → poisson / negative_binomial           │
│     └─→ Timestamps in window → clustered_uniform                   │
│                                                                      │
│  4a. SELECT NETWORK TOPOLOGY (if network.required=true)             │
│      Read pattern_type + cardinality from contract schema:         │
│      └─→ pattern_type="aggregation" + many-to-one → funnel         │
│      └─→ pattern_type="layering" + chain → chain                   │
│      └─→ pattern_type="coordination" → hub_spoke                   │
│      └─→ secondary_pattern → overlay additional structure          │
│                                                                      │
│  5. SET PARAMETERS                                                   │
│     Derive distribution parameters from constraints:                │
│     └─→ "under $10K" + structuring → μ=log(9200), σ=0.04          │
│     └─→ "multiple (6-10)" → λ=7, truncate [6,10]                   │
│     └─→ "8 depositors to 1 account" → funnel(n_sources=8)          │
│                                                                      │
│  6. EMIT SEEDED CONTRACT                                             │
│     Output complete specification with:                             │
│     └─→ Distribution family for each parameter                     │
│     └─→ Concrete parameter values                                  │
│     └─→ Rationale for each choice                                  │
│     └─→ Network topology specification (if applicable)             │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Technique Gap Detection

When the Seeder encounters a parameter type not covered by existing techniques:

```
┌─────────────────────────────────────────────────────────────────────┐
│  TECHNIQUE GAP WORKFLOW                                              │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  3a. IDENTIFY GAP                                                    │
│      Describe what's missing from the techniques file              │
│      └─→ "Parameter 'reputation_score' has no matching technique"  │
│      └─→ "Network pattern 'mesh' is not defined"                   │
│                                                                      │
│  3b. PROPOSE TECHNIQUE                                               │
│      Suggest distribution/sampling approach:                        │
│                                                                      │
│      Option A: Use existing technique with modification            │
│        └─→ "Use beta distribution (similar to probability)"        │
│                                                                      │
│      Option B: Add new technique to appropriate category           │
│        └─→ "Add 'reputation_score' using beta(α=2, β=5)"          │
│                                                                      │
│      Option C: Map to existing technique                           │
│        └─→ "Semantically equivalent to 'probability_score'"        │
│                                                                      │
│      Option D: Mark as out-of-scope                                │
│        └─→ "Cannot simulate this parameter type"                   │
│                                                                      │
│  3c. USER APPROVAL                                                   │
│      User selects or refines proposal                              │
│                                                                      │
│  3d. UPDATE TECHNIQUES FILE                                          │
│      If user approves new technique:                               │
│      └─→ Add technique to simulation_techniques.md                 │
│      └─→ Update Change Log with date and trigger                   │
│                                                                      │
│  3e. CONTINUE                                                        │
│      Return to step 4 (SELECT) with expanded techniques            │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

### Example: Gap Detection and Resolution

**Contract Schema includes**: `jurisdiction_familiarity: "how well actor knows jurisdiction"`

```
Seeder: I've detected a gap in the techniques file.

The parameter 'jurisdiction_familiarity' has semantic type 'knowledge_level',
but simulation_techniques.md doesn't have a technique for this.

How would you like to proceed?

  [A] Use beta distribution (α=2, β=2) for familiarity scores
      └─ Range [0,1], centered around 0.5 with variance

  [B] Use categorical distribution with levels [low, medium, high]
      └─ Discrete levels with configurable probabilities

  [C] Map to existing 'probability_score' technique
      └─ Treat as probability, use beta(α=2, β=5)

  [D] Mark as out-of-scope for simulation
      └─ Exclude from seeded contract

User selects: A

Seeder: Adding 'knowledge_score' technique to simulation_techniques.md...

Added:
  - Category: Distribution Families / Scores
  - Technique: knowledge_score
  - Distribution: beta(α=2, β=2)
  - Updated Change Log

Now continuing with seeding using the new technique.
```

---

## Decision Matrix

The Seeder uses this decision matrix to select techniques based on parameter semantics:

### Distribution Selection

| Semantic Type | Constraint | Technique | Parameters |
|---------------|------------|-----------|------------|
| **currency_amount** | near threshold | truncated_lognormal | μ=log(threshold×0.92), σ=0.05, upper=threshold-1 |
| **currency_amount** | general | lognormal | μ, σ based on expected range |
| **currency_amount** | heavy-tailed | pareto | α=1.5, x_m=minimum |
| **discrete_count** | small range | poisson | λ=midpoint of range |
| **discrete_count** | overdispersed | negative_binomial | r, p from mean/variance |
| **time_window** | clustered | clustered_uniform | cluster_factor=0.3-0.5 |
| **time_window** | uniform | uniform | window bounds |
| **inter_arrival** | rapid | exponential | λ=high (>0.5/hour) |
| **inter_arrival** | normal | exponential | λ based on expected rate |
| **fixed_enum** | single value | categorical | p=[1.0] |
| **enum** | multiple values | weighted_categorical | domain-informed weights |

### Network Topology Selection

The Seeder reads the **pattern_type** and **cardinality** from the Specifier's contract schema and selects the appropriate topology:

| Pattern Type (from Specifier) | Cardinality | Topology | Key Parameters |
|-------------------------------|-------------|----------|----------------|
| **aggregation** | many-to-one | funnel | n_sources, n_sinks=1 |
| **distribution** | one-to-many | fan_out | n_sources=1, n_destinations |
| **layering** | chain | chain | chain_length, amount_decay |
| **coordination** | many-to-many | hub_spoke | n_spokes, hub_role, shared_attrs |
| **ownership** | hierarchical | shell_cascade | depth, branching_factor |
| **circular** | cyclic | round_trip | cycle_length, jurisdictions |
| **coordination** + **aggregation** | hybrid | hub_spoke + funnel | Combined parameters |

> [!note] Pattern Type from Specifier
> The Specifier identifies the semantic pattern (aggregation, layering, etc.) based on red flag keywords. The Seeder maps this to a concrete topology from [[simulation_techniques|Simulation Techniques]].

### Sampling Pattern Selection

| Red Flag Pattern | Sampling Pattern | Trigger |
|------------------|------------------|---------|
| Structuring | threshold_avoidance | "under threshold", "below reporting" |
| Layering | rapid_movement | "quick transfers", "multiple hops" |
| Smurfing | distributed_deposits | "multiple depositors", "aggregation" |
| Round-tripping | round_tripping | "return to origin", "circular" |
| Burst activity | burst_and_dormancy | "intense activity", "then dormant" |

---

## Contract Schema → Seeded Contract

### Input: Contract Schema (from Specifier)

```yaml
contract_schema:
  red_flag: "Multiple cash deposits under $10K within 5 days"

  primitives: [Transaction, Account]

  parameters:
    transaction:
      - name: "amount"
        constraint: "under $10,000"
        semantic: "currency_amount"

      - name: "channel"
        constraint: "cash"
        semantic: "fixed_enum"

      - name: "count"
        constraint: "multiple (user specified 6-10)"
        semantic: "discrete_count"

      - name: "window_days"
        constraint: "5"
        semantic: "time_window"

    account:
      - name: "count"
        constraint: "1"
        semantic: "fixed_count"
```

### Output: Seeded Contract

```yaml
seeded_contract:
  red_flag: "Multiple cash deposits under $10K within 5 days"
  generated_at: "2026-02-19T14:30:00Z"
  seeder_version: "1.0"

  primitives: [Transaction, Account]

  parameters:
    transaction:
      - name: "amount"
        distribution:
          family: "truncated_lognormal"
          params:
            mu: 9.13          # log($9,200)
            sigma: 0.04       # tight clustering
            lower: 5000       # minimum realistic
            upper: 9999       # just under threshold
        rationale: "Structuring pattern - amounts cluster just below $10K threshold"
        technique_source: "threshold_avoidance"

      - name: "channel"
        distribution:
          family: "categorical"
          params:
            values: ["cash"]
            probabilities: [1.0]
        rationale: "Fixed value from constraint"
        technique_source: "fixed_enum"

      - name: "count"
        distribution:
          family: "poisson"
          params:
            lambda: 7
          truncation:
            lower: 6
            upper: 10
        rationale: "User specified range [6-10], Poisson centered at midpoint"
        technique_source: "poisson"

      - name: "timestamps"
        distribution:
          family: "clustered_uniform"
          params:
            window_days: 5
            cluster_factor: 0.35
            n_clusters: 2
        rationale: "Structuring deposits often clustered in 1-2 day bursts"
        technique_source: "clustered_uniform"

    account:
      - name: "count"
        distribution:
          family: "fixed"
          params:
            value: 1
        rationale: "Single account specified"
        technique_source: "fixed_value"
```

---

## Complex Example: Network Red Flag

### Input: Contract Schema (from Specifier)

```yaml
contract_schema:
  red_flag: "Persons sharing addresses making cash deposits that funnel to single foreign beneficiary"

  primitives: [Transaction, Account, Entity, Relationship, Jurisdiction]

  # ─────────────────────────────────────────────────────────
  # NETWORK SEMANTICS (provided by Specifier)
  # Seeder uses this to select topology
  # ─────────────────────────────────────────────────────────
  network:
    required: true
    pattern_type: "aggregation"           # ← Key input for Seeder
    cardinality: "many-to-one"
    description: "Multiple depositors aggregating funds to single foreign account"
    secondary_pattern: "coordination"     # ← Shared address indicates coordination

  parameters:
    transaction:
      - name: "amount"
        constraint: "cash deposits, typical structuring range"
        semantic: "currency_amount"
      - name: "channel"
        constraint: "cash"
        semantic: "fixed_enum"
      - name: "per_entity_count"
        constraint: "multiple per depositor"
        semantic: "discrete_count"

    entity:
      - role: "depositor"
        type: "person"
        count: {min: 6, max: 10}
        semantic: "entity_count"
      - role: "beneficiary"
        type: "account"
        count: 1
        semantic: "fixed_count"

    relationship:
      - type: "shared_address"
        between: ["depositor", "depositor"]
        semantic: "network_pattern"
      - type: "deposits_to"
        from: "depositor"
        to: "beneficiary"
        cardinality: "many-to-one"
        semantic: "network_pattern"

    jurisdiction:
      - name: "beneficiary_country"
        constraint: "high-risk"
        semantic: "jurisdiction_risk"
```

### Seeder Decision Process

```
1. Read network.pattern_type: "aggregation"
2. Read network.cardinality: "many-to-one"
3. Read network.secondary_pattern: "coordination"

→ Decision: Use FUNNEL topology (aggregation + many-to-one)
            with SHARED_ADDRESS clustering (coordination)

→ Look up parameters in simulation_techniques.md
```

### Output: Seeded Contract

```yaml
seeded_contract:
  red_flag: "Persons sharing addresses making cash deposits..."
  generated_at: "2026-02-19T14:45:00Z"

  primitives: [Transaction, Account, Entity, Relationship, Jurisdiction]

  parameters:
    transaction:
      - name: "amount"
        distribution:
          family: "truncated_lognormal"
          params:
            mu: 9.0           # ~$8,100
            sigma: 0.15       # moderate spread
            lower: 3000
            upper: 9999
        rationale: "Structuring range with more variance than single-actor"
        technique_source: "threshold_avoidance"

      - name: "channel"
        distribution:
          family: "categorical"
          params:
            values: ["cash"]
            probabilities: [1.0]
        rationale: "Fixed from constraint"

      - name: "per_entity_count"
        distribution:
          family: "poisson"
          params:
            lambda: 4
          truncation: {lower: 2, upper: 8}
        rationale: "Each depositor makes multiple deposits"

    entity:
      - role: "depositor"
        count:
          distribution:
            family: "poisson"
            params:
              lambda: 8
            truncation: {lower: 6, upper: 10}
        attributes:
          name:
            generator: "faker"
            params: {locale: "en_US"}
          address:
            generator: "grouped_faker"
            params:
              n_groups: 2              # 2 shared addresses
              group_distribution: "uniform"
        rationale: "6-10 depositors sharing 2 addresses"

      - role: "beneficiary"
        count:
          distribution:
            family: "fixed"
            params: {value: 1}
        attributes:
          bank:
            generator: "faker"
            params: {type: "international_bank"}
          country:
            generator: "reference"
            params: {source: "high_risk_jurisdictions"}

    network:
      # Derived from: pattern_type=aggregation, cardinality=many-to-one
      topology: "funnel"
      params:
        n_sources:
          distribution: "poisson"
          params: {lambda: 8}
        n_sinks: 1
        source_clustering:
          # Derived from: secondary_pattern=coordination
          type: "shared_address"
          n_groups: 2
          group_size_distribution: "uniform"
      rationale: |
        Pattern type 'aggregation' + cardinality 'many-to-one' → funnel topology
        Secondary pattern 'coordination' → add shared_address clustering
      technique_source: "funnel (Network Topologies) + shared_address (Sampling Patterns)"

    jurisdiction:
      - name: "beneficiary_country"
        distribution:
          family: "categorical"
          params:
            values: ["Cayman Islands", "Panama", "British Virgin Islands", "Seychelles"]
            probabilities: [0.3, 0.3, 0.25, 0.15]
        rationale: "Common offshore/secrecy jurisdictions"
        technique_source: "reference:high_risk_jurisdictions"
```

---

## Implementation

### LangChain Deep Agents Tool Signatures

```python
from langchain_core.tools import tool

class SeederAgent:
    @tool
    def load_techniques(self) -> dict:
        """
        Load simulation techniques from simulation_techniques.md.
        Returns: {distributions: [...], patterns: [...], topologies: [...]}
        """
        ...

    @tool
    def analyze_parameters(
        self,
        contract_schema: dict
    ) -> list[dict]:
        """
        Analyze parameters and identify semantic types.
        Returns: [{name, semantic, constraints, suggested_technique}]
        """
        ...

    @tool
    def detect_technique_gaps(
        self,
        parameters: list[dict],
        available_techniques: dict
    ) -> dict:
        """
        Check if all parameter semantics have matching techniques.
        Returns: {has_gaps: bool, gaps: [{parameter, semantic, suggested_resolution}]}
        """
        ...

    @tool
    def select_technique(
        self,
        parameter: dict,
        available_techniques: dict
    ) -> dict:
        """
        Select best technique for a parameter based on semantic type.
        Returns: {technique_name, distribution_family, rationale}
        """
        ...

    @tool
    def set_parameters(
        self,
        technique: dict,
        constraints: dict
    ) -> dict:
        """
        Derive concrete distribution parameters from constraints.
        Returns: {params: {...}, rationale: str}
        """
        ...

    @tool
    def emit_seeded_contract(
        self,
        contract_schema: dict,
        seeded_parameters: list[dict]
    ) -> dict:
        """
        Generate final seeded contract.
        Returns: Complete seeded_contract dict
        """
        ...

    @tool
    def extend_techniques(
        self,
        technique_type: str,      # "distribution", "pattern", "topology"
        category: str,
        definition: dict,
        triggered_by: str
    ) -> dict:
        """
        Add new technique to simulation_techniques.md.
        Updates the techniques file and change log.
        Returns: {success: bool, updated_file: str}
        """
        ...
```

### MCP Tool Schemas

```yaml
tools:
  - name: "load_techniques"
    description: "Load available simulation techniques from reference file"
    parameters: {}
    returns:
      distributions:
        type: array
      patterns:
        type: array
      topologies:
        type: array

  - name: "analyze_parameters"
    description: "Analyze contract schema parameters and identify semantics"
    parameters:
      contract_schema:
        type: object
        required: true
    returns:
      parameters:
        type: array
        items:
          type: object
          properties:
            name:
              type: string
            semantic:
              type: string
            constraints:
              type: object
            suggested_technique:
              type: string

  - name: "detect_technique_gaps"
    description: "Check if parameter semantics have matching techniques"
    parameters:
      parameters:
        type: array
      available_techniques:
        type: object
    returns:
      has_gaps:
        type: boolean
      gaps:
        type: array
        items:
          type: object
          properties:
            parameter:
              type: string
            semantic:
              type: string
            suggested_resolution:
              type: string

  - name: "select_technique"
    description: "Select best technique for a parameter"
    parameters:
      parameter:
        type: object
      available_techniques:
        type: object
    returns:
      technique_name:
        type: string
      distribution_family:
        type: string
      rationale:
        type: string

  - name: "set_parameters"
    description: "Derive concrete distribution parameters from constraints"
    parameters:
      technique:
        type: object
      constraints:
        type: object
    returns:
      params:
        type: object
      rationale:
        type: string

  - name: "emit_seeded_contract"
    description: "Generate final seeded contract"
    parameters:
      contract_schema:
        type: object
      seeded_parameters:
        type: array
    returns:
      seeded_contract:
        type: object

  - name: "extend_techniques"
    description: "Add new technique to simulation_techniques.md"
    parameters:
      technique_type:
        type: string
        enum: [distribution, pattern, topology]
      category:
        type: string
      definition:
        type: object
      triggered_by:
        type: string
    returns:
      success:
        type: boolean
      updated_file:
        type: string
```

---

## Downstream Integration

### Seeded Contract Consumption Flow

```
┌─────────────────────────────────────────────────────────────────────┐
│  DOWNSTREAM CONSUMPTION                                              │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  Seeded Contract                                                    │
│       │                                                             │
│       ├──→ PRE-VALIDATION                                           │
│       │    └─→ Schema validation                                   │
│       │    └─→ Distribution parameter bounds check                 │
│       │    └─→ Network topology consistency check                  │
│       │                                                             │
│       ├──→ SIMULATOR AGENT                                          │
│       │    └─→ Sample from distributions                           │
│       │    └─→ Generate network structure                          │
│       │    └─→ Apply temporal patterns                             │
│       │    └─→ Create synthetic transactions                       │
│       │                                                             │
│       ├──→ VERIFIER AGENT                                           │
│       │    └─→ Calculate metrics and evaluate assertions            │
│       │    └─→ Emit PASS or feedback for Seeder adjustment          │
│       │                                                             │
│       └──→ FINAL OUTPUT                                             │
│            └─→ Validated transaction dataset (CSV/JSON)             │
│            └─→ Entity dataset                                       │
│            └─→ Relationship graph                                   │
│            └─→ Metadata (red flag, parameters used, iteration)      │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## References

- [[simulation_techniques|Simulation Techniques]] - Techniques reference file
- [[red_flag_specifier_agent|Specifier Agent]] - Upstream agent producing contract schemas
- [[red_flag_data_model|Data Model]] - Primitives used in contracts
- [[LLM-Based AML Transaction Simulation - Research Notes|Research Notes]] - Overall system architecture
