# Red Flag Specifier Agent

**Related:** [[red_flag_data_model|Data Model]] | [[red_flag_seeder_agent|Seeder Agent]] | [[red_flag_simulator_agent|Simulator Agent]] | [[red_flag_verifier_agent|Verifier Agent]] | [[Red_flag_types|Red Flag Taxonomy]] | [[agentic_system_design|System Design]]

---

## Overview

The **Red Flag Specifier Agent** is the first stage of the four-agent pipeline. It takes a natural language red flag as input and produces a **contract schema** specifying the structure and constraints needed for simulation.

```
Red Flag → SPECIFIER AGENT → Contract Schema → (Seeder Agent)
               (user-facing)      (structure only)
```

> [!note] Four-Agent Pipeline Context
> The Specifier focuses on **what** to simulate (structure, parameters, constraints).
> The [[red_flag_seeder_agent|Seeder Agent]] focuses on **how** to simulate (distributions, values).
> Downstream, the [[red_flag_simulator_agent|Simulator Agent]] executes generation and the [[red_flag_verifier_agent|Verifier Agent]] validates outputs for iteration.

### Key Design Decisions

| Decision | Rationale |
|----------|-----------|
| **User-facing** | Interactive agent that confirms structure with user |
| **Primitive-based** | Selects composable building blocks from data model |
| **Inference-first** | Proposes structure, user confirms/refines |
| **Ask for unknowns** | Explicitly requests values for parameters it cannot determine |
| **Schema-only output** | No distribution details - those come from Seeder |
| **Evolving model** | Can extend data model when gaps are found |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                    RED FLAG SPECIFIER AGENT                          │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  INPUT: "Multiple cash deposits under $10K within 5 days"           │
│                              │                                       │
│                       ┌──────▼──────┐                               │
│                       │  SPECIFIER  │                               │
│                       │    AGENT    │                               │
│                       └──────┬──────┘                               │
│                              │                                       │
│            ┌─────────────────┼─────────────────┐                    │
│            │    DATA MODEL PRIMITIVES          │                    │
│            │  ┌────────────────────────────┐   │                    │
│            │  │ Transaction │ Account      │   │                    │
│            │  │ Entity      │ Persona      │   │                    │
│            │  │ Relationship│ Timeline     │   │                    │
│            │  │ Event       │ Jurisdiction │   │                    │
│            │  └────────────────────────────┘   │                    │
│            │         Agent selects relevant    │                    │
│            └─────────────────┬─────────────────┘                    │
│                              │                                       │
│                              ▼                                       │
│       ┌─────────────────────────────────────────┐                   │
│       │           USER INTERACTION              │                   │
│       │  • Confirm inferred constraints         │                   │
│       │  • Answer questions for unknowns        │                   │
│       │  • Select from options                  │                   │
│       └─────────────────────┬───────────────────┘                   │
│                              │                                       │
│                       ┌──────▼──────┐                               │
│                       │  CONTRACT   │                               │
│                       │   SCHEMA    │                               │
│                       └─────────────┘                               │
│                                                                      │
│  OUTPUT: {primitives, parameters, constraints, semantics}           │
│          (NO distribution details - passed to Seeder)               │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Agent Workflow

```
┌─────────────────────────────────────────────────────────────────────┐
│  SPECIFIER AGENT WORKFLOW                                            │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  1. ANALYZE                                                          │
│     Parse red flag, identify what needs to be simulated             │
│     └─→ "under $10K" → amount threshold constraint                  │
│     └─→ "within 5 days" → time window constraint                    │
│     └─→ "cash deposits" → channel = cash, type = deposit            │
│                                                                      │
│  2. SELECT PRIMITIVES                                                │
│     Choose building blocks from unified data model                  │
│     └─→ This red flag needs: Transaction, Account                   │
│     └─→ Does NOT need: Persona, Relationship, Event                 │
│                                                                      │
│  3. DETECT GAPS (if any)                                             │
│     Check if red flag requires elements not in current model        │
│     └─→ If gap found → go to EXTEND MODEL step                      │
│     └─→ If no gap → continue to EXTRACT                             │
│                                                                      │
│  4. EXTRACT                                                          │
│     Pull explicit values stated in red flag text                    │
│     └─→ threshold: 10000 (from "$10K")                              │
│     └─→ window_days: 5 (from "5 days")                              │
│     └─→ channel: cash (from "cash deposits")                        │
│                                                                      │
│  5. INFER                                                            │
│     Derive constraints from context and domain knowledge            │
│     └─→ "multiple" → count constraint: range                        │
│     └─→ "under threshold" → amount constraint: upper bound          │
│     └─→ pattern recognition → structuring semantic                  │
│                                                                      │
│  6. ASK USER                                                         │
│     Request values for parameters that cannot be determined         │
│     └─→ "How many deposits? [3-5] [6-10] [Other]"                   │
│     └─→ "Same branch or different?"                                 │
│                                                                      │
│  7. EMIT CONTRACT SCHEMA                                             │
│     Output structure with constraints and semantics                 │
│     └─→ Organized by primitive                                      │
│     └─→ Each parameter has semantic type for Seeder                 │
│     └─→ NO distribution details (Seeder adds those)                 │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Model Extension Workflow

When a gap is detected in the data model:

```
┌─────────────────────────────────────────────────────────────────────┐
│  EXTEND MODEL (triggered from step 3 when gap detected)             │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  3a. IDENTIFY GAP                                                    │
│      Describe what's missing from the current model                 │
│      └─→ "This red flag mentions 'invoice amount' which is not     │
│           a field on Transaction"                                   │
│      └─→ "This pattern involves 'vehicle' which is not an          │
│           Entity type"                                              │
│                                                                      │
│  3b. PROPOSE OPTIONS                                                 │
│      Present user with resolution choices:                          │
│                                                                      │
│      Option A: Add new field to existing primitive                  │
│        └─→ "Add 'invoice_amount' field to Transaction"              │
│                                                                      │
│      Option B: Add new enum value                                   │
│        └─→ "Add 'vehicle' to Entity.type enum"                      │
│                                                                      │
│      Option C: Create new primitive                                 │
│        └─→ "Create 'TradeDocument' primitive for TBML patterns"    │
│                                                                      │
│      Option D: Map to existing element                              │
│        └─→ "This is semantically equivalent to existing field X"   │
│                                                                      │
│      Option E: Mark as out-of-scope                                 │
│        └─→ "Cannot simulate this aspect (e.g., document content)"  │
│                                                                      │
│  3c. USER SELECTS                                                    │
│      User chooses how to resolve the gap                            │
│                                                                      │
│  3d. UPDATE DATA MODEL                                               │
│      Agent writes new element to red_flag_data_model.md:            │
│      └─→ Add field/enum/primitive definition                       │
│      └─→ Update Change Log with date and trigger                   │
│                                                                      │
│  3e. CONTINUE                                                        │
│      Return to step 4 (EXTRACT) with extended model                 │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Parameter Sources

Each parameter in the schema has a **source** indicating how it was determined:

| Source | Description | Agent Action |
|--------|-------------|--------------|
| **extracted** | Value directly stated in red flag text | Present for confirmation |
| **inferred** | Value derived from context/reasoning | Present with explanation |
| **user_input** | Agent asked user explicitly | Record user's answer |
| **default** | Standard value for this primitive | Present as suggestion |

---

## Contract Schema Format

### Key Differences from Seeded Contract

| Contract Schema (Specifier) | Seeded Contract (Seeder) |
|-----------------------------|--------------------------|
| Constraints: "under $10,000" | Distribution: truncated_lognormal(μ=9.13, σ=0.04) |
| Semantic: "currency_amount" | Distribution family + parameters |
| Structure only | Ready to simulate |
| User-confirmed | Autonomously generated |

### Schema Structure

```yaml
contract_schema:
  # ─────────────────────────────────────────────────────────
  # METADATA
  # ─────────────────────────────────────────────────────────
  red_flag: string              # Original input
  generated_at: datetime        # When schema was created
  version: string               # Schema version

  # ─────────────────────────────────────────────────────────
  # PRIMITIVES USED
  # ─────────────────────────────────────────────────────────
  primitives: [string]          # List of primitives needed

  # ─────────────────────────────────────────────────────────
  # PARAMETERS (organized by primitive)
  # Note: Contains constraints and semantics, NOT distributions
  # ─────────────────────────────────────────────────────────

  transaction:
    - name: string
      source: string            # extracted, inferred, user_input, default
      constraint: string        # Human-readable constraint
      semantic: string          # Type for Seeder: currency_amount, discrete_count, etc.

  entity:
    - role: string              # e.g., "depositor", "beneficiary"
      type: string              # person, company, trust
      count: int | object       # Fixed or {min, max}
      semantic: string

  relationship:
    - type: string              # shared_address, owns, etc.
      from_role: string
      to_role: string
      cardinality: string       # many-to-one, many-to-many, etc.
      semantic: string          # network_pattern for Seeder

  # ─────────────────────────────────────────────────────────
  # NETWORK (when multiple related entities are involved)
  # Specifier identifies pattern type; Seeder selects topology
  # ─────────────────────────────────────────────────────────
  network:
    required: bool              # Whether network structure is needed
    pattern_type: string        # aggregation, distribution, layering, coordination, ownership, circular
    cardinality: string         # many-to-one, one-to-many, chain, cyclic, mesh
    description: string         # Human-readable explanation
```

---

## Example: Contract Schema (Simple - No Network)

**Red Flag:** "Multiple cash deposits under $10K within 5 days"

This red flag involves a **single actor** making multiple deposits - no network structure needed.

```yaml
contract_schema:
  red_flag: "Multiple cash deposits under $10K within 5 days"
  generated_at: "2026-02-19T14:00:00Z"
  version: "3.0"

  primitives: ["Transaction", "Account"]

  # No network section - single actor pattern
  network:
    required: false

  transaction:
    - name: "amount"
      source: "extracted"
      constraint: "under $10,000"
      semantic: "currency_amount"
      extraction_text: "$10K"

    - name: "channel"
      source: "extracted"
      constraint: "cash"
      semantic: "fixed_enum"
      extraction_text: "cash deposits"

    - name: "type"
      source: "inferred"
      constraint: "deposit"
      semantic: "fixed_enum"

    - name: "count"
      source: "user_input"
      constraint: "6 to 10"
      semantic: "discrete_count"

    - name: "window_days"
      source: "extracted"
      constraint: "5"
      semantic: "time_window"
      extraction_text: "5 days"

  account:
    - name: "count"
      source: "default"
      constraint: "1"
      semantic: "fixed_count"
```

Note: No distributions - the [[red_flag_seeder_agent|Seeder Agent]] will add those.

---

## Example: Contract Schema (Network)

**Red Flag:** "Persons sharing addresses making cash deposits that funnel to single foreign beneficiary"

```yaml
contract_schema:
  red_flag: "Persons sharing addresses making cash deposits..."
  generated_at: "2026-02-19T14:15:00Z"
  version: "3.0"

  primitives: ["Transaction", "Account", "Entity", "Relationship", "Jurisdiction"]

  # ─────────────────────────────────────────────────────────
  # NETWORK SEMANTICS (Specifier identifies pattern type)
  # ─────────────────────────────────────────────────────────
  network:
    required: true
    pattern_type: "aggregation"           # ← Specifier identifies this
    cardinality: "many-to-one"            # ← From "funnel to single"
    description: "Multiple depositors aggregating funds to single foreign account"
    # Note: Seeder will select specific topology (e.g., funnel) and parameterize

  transaction:
    - name: "amount"
      source: "inferred"
      constraint: "typical structuring range (below CTR)"
      semantic: "currency_amount"

    - name: "channel"
      source: "extracted"
      constraint: "cash"
      semantic: "fixed_enum"

    - name: "per_entity_count"
      source: "user_input"
      constraint: "3 to 6"
      semantic: "discrete_count"

  entity:
    - role: "depositor"
      type: "person"
      count: {min: 6, max: 10}
      semantic: "entity_count"
      attributes: ["name", "address"]

    - role: "beneficiary"
      type: "account"
      count: 1
      semantic: "fixed_count"
      attributes: ["bank", "country"]

  relationship:
    - type: "shared_address"
      from_role: "depositor"
      to_role: "depositor"
      cardinality: "many-to-many"
      semantic: "network_pattern"
      secondary_pattern: "coordination"   # ← Shared address indicates coordination
      attributes:
        groups: 2  # 2 addresses shared among depositors

    - type: "deposits_to"
      from_role: "depositor"
      to_role: "beneficiary"
      cardinality: "many-to-one"
      semantic: "network_pattern"

  jurisdiction:
    - name: "beneficiary_country"
      source: "inferred"
      constraint: "high-risk"
      semantic: "jurisdiction_risk"
      reasoning: "'Foreign beneficiary' suggests high-risk destination"
```

> [!note] Seeder Will Add
> The Seeder reads `pattern_type: aggregation` + `cardinality: many-to-one` and selects the **funnel topology** with specific parameters (n_sources, edge_type, etc.)

---

## Semantic Types

The Specifier assigns semantic types to parameters so the Seeder knows how to handle them:

| Semantic Type | Description | Seeder Treatment |
|---------------|-------------|------------------|
| **currency_amount** | Financial amount | Distribution selection based on constraints |
| **discrete_count** | Integer count | Poisson/negative binomial |
| **time_window** | Duration constraint | Timing distribution |
| **fixed_enum** | Single fixed value | Categorical with p=1.0 |
| **enum** | Choice from values | Weighted categorical |
| **entity_count** | Number of entities | Count distribution |
| **network_pattern** | Relationship structure | Network topology selection |
| **jurisdiction_risk** | Geographic risk level | Reference lookup |

---

## Network Semantic Detection

When a red flag involves relationships between multiple entities, the Specifier identifies the **network pattern type** to guide the Seeder's topology selection.

### Network Pattern Types

| Pattern Type | Description | Keywords in Red Flag | Example |
|--------------|-------------|---------------------|---------|
| **aggregation** | Multiple sources → single destination | "funnel", "aggregate", "collect", "multiple depositors to one account" | Smurfing |
| **distribution** | Single source → multiple destinations | "distribute", "disperse", "fan out", "split" | Payroll fraud |
| **layering** | Sequential transfers through intermediaries | "through multiple accounts", "chain", "layers", "hops" | Classic layering |
| **coordination** | Central actor coordinating peripheral actors | "shared address", "same phone", "coordinator", "mules" | Money mule networks |
| **ownership** | Hierarchical control/ownership | "beneficial owner", "shell companies", "subsidiaries" | Corporate obfuscation |
| **circular** | Funds returning to origin | "round-trip", "back to", "cycle", "return" | Trade-based ML |

### Network Detection Workflow

```
┌─────────────────────────────────────────────────────────────────────┐
│  NETWORK SEMANTIC DETECTION (within ANALYZE step)                    │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  1. DETECT NETWORK REQUIREMENT                                       │
│     Does the red flag involve multiple related entities?            │
│     └─→ "Multiple persons" → Yes, network required                  │
│     └─→ "Single account behavior" → No network needed               │
│                                                                      │
│  2. IDENTIFY PATTERN TYPE                                            │
│     What is the flow/relationship structure?                        │
│     └─→ "funnel to single beneficiary" → aggregation               │
│     └─→ "through chain of accounts" → layering                     │
│     └─→ "sharing an address" → coordination                        │
│                                                                      │
│  3. DETERMINE CARDINALITY                                            │
│     What are the counts/relationships?                              │
│     └─→ "8 depositors to 1 account" → many-to-one                  │
│     └─→ "A→B→C→D transfers" → chain (sequential)                   │
│     └─→ "shared among group" → many-to-many                        │
│                                                                      │
│  4. ADD TO CONTRACT SCHEMA                                           │
│     Include network section with:                                   │
│     └─→ pattern_type: aggregation|layering|coordination|...        │
│     └─→ cardinality: many-to-one|one-to-many|chain|...             │
│     └─→ description: human-readable explanation                    │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

### Contract Schema: Network Section

When a network is detected, include in the contract schema:

```yaml
network:
  required: true
  pattern_type: string       # aggregation, distribution, layering, etc.
  cardinality: string        # many-to-one, one-to-many, chain, etc.
  description: string        # Human-readable explanation
  entities:
    - role: string           # e.g., "depositor", "intermediary"
      type: string           # person, company, account
      count: int | {min, max}
  edges:
    - type: string           # deposits_to, transfers_to, owns, etc.
      from_role: string
      to_role: string
```

> [!note] Seeder Handles Topology
> The Specifier provides **pattern_type** and **cardinality**. The [[red_flag_seeder_agent|Seeder Agent]] uses these to select the specific topology (funnel, chain, hub-spoke, etc.) and parameterize it.

---

## Implementation

### LangChain Deep Agents Tool Signatures

```python
from langchain_core.tools import tool

class SpecifierAgent:
    @tool
    def analyze_red_flag(self, red_flag: str) -> dict:
        """
        Analyze red flag and identify required primitives.
        Returns: {primitives: [...], reasoning: "..."}
        """
        ...

    @tool
    def extract_parameters(
        self,
        red_flag: str,
        primitives: list[str]
    ) -> list[dict]:
        """
        Extract/infer parameters with constraints and semantics.
        Returns: [{name, source, constraint, semantic, ...}, ...]
        """
        ...

    @tool
    def ask_user_questions(
        self,
        questions: list[dict]
    ) -> dict:
        """
        Ask user for unknown parameters.
        Input: [{question, options}, ...]
        Returns: {param_name: selected_value, ...}
        """
        ...

    @tool
    def emit_contract_schema(
        self,
        red_flag: str,
        primitives: list[str],
        parameters: dict
    ) -> dict:
        """
        Generate contract schema (structure only, no distributions).
        Returns: Complete contract_schema dict
        """
        ...

    @tool
    def detect_model_gaps(
        self,
        red_flag: str,
        required_elements: list[str]
    ) -> dict:
        """
        Check if red flag requires elements not in current data model.
        Returns: {has_gaps: bool, gaps: [{element, gap_type, suggested_resolution}]}
        """
        ...

    @tool
    def extend_data_model(
        self,
        extension_type: str,  # "new_field", "new_enum_value", "new_primitive"
        primitive: str,
        definition: dict,
        triggered_by: str
    ) -> dict:
        """
        Add new element to red_flag_data_model.md.
        Updates the data model file and change log.
        Returns: {success: bool, updated_file: str}
        """
        ...
```

### MCP Tool Schemas

```yaml
tools:
  - name: "analyze_red_flag"
    description: "Analyze red flag and identify required data model primitives"
    parameters:
      red_flag:
        type: string
        description: "Natural language red flag description"
    returns:
      primitives:
        type: array
        items: {type: string}
      reasoning:
        type: string

  - name: "construct_schema"
    description: "Construct contract schema from red flag with user interaction"
    parameters:
      red_flag:
        type: string
      options:
        type: object
        properties:
          skip_confirmation:
            type: boolean
            default: false
    returns:
      contract_schema:
        type: object

  - name: "validate_schema"
    description: "Validate contract schema against expected format"
    parameters:
      schema:
        type: object
    returns:
      valid:
        type: boolean
      errors:
        type: array

  - name: "detect_model_gaps"
    description: "Check if red flag requires elements not in current data model"
    parameters:
      red_flag:
        type: string
      required_elements:
        type: array
    returns:
      has_gaps:
        type: boolean
      gaps:
        type: array

  - name: "extend_data_model"
    description: "Add new element to red_flag_data_model.md"
    parameters:
      extension_type:
        type: string
        enum: [new_field, new_enum_value, new_primitive]
      primitive:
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

## Pipeline Integration

```
┌─────────────────────────────────────────────────────────────────────┐
│  FULL FOUR-AGENT PIPELINE                                            │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  Red Flag: "Multiple cash deposits under $10K within 5 days"        │
│       │                                                             │
│       ▼                                                             │
│  ┌─────────────────────────────────────────┐                        │
│  │      SPECIFIER AGENT                    │                        │
│  │  • Analyzes red flag                    │                        │
│  │  • Selects primitives                   │                        │
│  │  • Extracts constraints                 │                        │
│  │  • Asks user for unknowns              │                        │
│  │  • Emits contract SCHEMA               │                        │
│  └─────────────────────┬───────────────────┘                        │
│                        │                                             │
│                        ▼                                             │
│  Contract Schema: {constraints, semantics}                          │
│                        │                                             │
│                        ▼                                             │
│  ┌─────────────────────────────────────────┐                        │
│  │      SEEDER AGENT (autonomous)          │                        │
│  │  • Reads simulation_techniques.md       │                        │
│  │  • Selects distributions                │                        │
│  │  • Sets parameters                      │                        │
│  │  • Emits SEEDED contract               │                        │
│  └─────────────────────┬───────────────────┘                        │
│                        │                                             │
│                        ▼                                             │
│  Seeded Contract: {distributions, values}                           │
│                        │                                             │
│                        ▼                                             │
│  ┌─────────────────────────────────────────┐                        │
│  │      SIMULATOR AGENT                    │                        │
│  │  • Samples from distributions           │                        │
│  │  • Generates transactions               │                        │
│  │  • Creates entity graph                 │                        │
│  └─────────────────────┬───────────────────┘                        │
│                        │                                             │
│                        ▼                                             │
│  ┌─────────────────────────────────────────┐                        │
│  │      VERIFIER AGENT                     │                        │
│  │  • Validates assertions/metrics         │                        │
│  │  • Emits PASS or feedback               │                        │
│  └─────────────────────┬───────────────────┘                        │
│                        │                                             │
│                        └──→ feedback loop to Seeder (if failed)     │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Handling Edge Cases

### Out-of-Scope Red Flags

```yaml
# Specifier recognizes non-simulatable red flags
if red_flag contains:
  - document verification → reject
  - KYC processes → reject
  - employee behavior → reject
  - "cannot be verified" → reject

Response:
  "This red flag cannot be simulated because it involves
   document verification / KYC processes / employee behavior.

   These are operational controls, not transaction patterns.

   Would you like to provide a transaction-based red flag instead?"
```

### Hybrid Red Flags

```yaml
# Red flag spans multiple traditional "types"
red_flag: "Restaurant worker receiving large cash deposits
           from persons sharing addresses"

# Specifier selects all needed primitives without forcing into one type:
primitives:
  - Transaction  # cash deposits
  - Account      # account holder
  - Entity       # worker + depositors
  - Persona      # restaurant worker profile
  - Relationship # shared addresses
  - Timeline     # baseline + deviation
```

### Ambiguous Values

```yaml
# When "multiple" or "frequent" is ambiguous
red_flag: "Frequent large cash deposits"

# Specifier infers reasonable range and asks user
inferred:
  count_constraint: "likely 10+ per month"
  reasoning: "'Frequent' in deposit context typically means 10+ per month"

questions:
  - "What frequency did you have in mind?"
    options: ["10-15/month", "15-25/month", "25+/month", "Other"]
```

---

## References

- [[red_flag_data_model|Data Model]] - Primitive definitions
- [[red_flag_seeder_agent|Seeder Agent]] - Downstream agent that adds distributions
- [[simulation_techniques|Simulation Techniques]] - Reference for Seeder
- [[Red_flag_types|Red Flag Taxonomy]] - Type definitions (for context)
- [[LLM-Based AML Transaction Simulation - Research Notes|Research Notes]] - Overall system architecture
