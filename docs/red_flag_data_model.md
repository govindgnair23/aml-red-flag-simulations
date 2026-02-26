# Red Flag Data Model

**Related:** [[Red_flag_types|Red Flag Taxonomy]] | [[red_flag_specifier_agent|Specifier Agent]] | [[red_flag_seeder_agent|Seeder Agent]]

---

## Overview

This document defines the **unified data model** used by the Red Flag Specifier Agent to construct scenario contracts. Rather than hardcoding type-specific schemas, the agent selects from a set of composable **primitives** based on what each red flag requires.

> [!important] Evolving Repository
> This data model is **not static**. When the Specifier Agent encounters a red flag requiring primitives or attributes not yet defined, it proposes extensions to the user. Upon approval, new elements are added to this file. The model grows organically as users analyze diverse red flags.

### Design Principles

1. **Composable**: Primitives combine to express any red flag complexity
2. **Evolvable**: New primitives and fields are added as gaps are discovered
3. **Downstream-friendly**: Each field includes hint types for simulation engines
4. **Flexible**: No rigid type boundaries - agent selects what's needed

---

## Model Extension Protocol

When the Specifier Agent identifies a gap in the data model:

```
┌─────────────────────────────────────────────────────────────────┐
│  MODEL EXTENSION WORKFLOW                                        │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  1. DETECT GAP                                                   │
│     Red flag requires data element not in current model         │
│     └─→ "Trade invoice amount" not in Transaction               │
│     └─→ "Vehicle" not a known Entity type                       │
│                                                                  │
│  2. PROPOSE OPTIONS                                              │
│     Present user with choices:                                  │
│     └─→ Add new field to existing primitive                     │
│     └─→ Create new primitive                                    │
│     └─→ Map to existing field (if semantically equivalent)      │
│     └─→ Mark as out-of-scope for simulation                     │
│                                                                  │
│  3. USER SELECTION                                               │
│     User chooses extension approach                             │
│                                                                  │
│  4. UPDATE DATA MODEL                                            │
│     Agent adds new element to this file:                        │
│     └─→ New field under existing primitive                      │
│     └─→ New primitive with initial fields                       │
│     └─→ Update to Change Log                                    │
│                                                                  │
│  5. CONTINUE CONTRACT                                            │
│     Use newly added element in current scenario contract        │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### Extension Types

| Gap Type | Resolution | Example |
|----------|------------|---------|
| **New field on existing primitive** | Add field to primitive definition | `invoice_amount` on Transaction |
| **New enum value** | Extend enum values list | Add `vehicle` to Entity.type |
| **New primitive** | Create new primitive section | `TradeDocument` primitive for TBML |
| **New relationship type** | Extend Relationship.type enum | Add `co_signer` relationship |
| **Semantic mapping** | Document that X maps to existing Y | `remittance` → Transaction.type: transfer |

### New Field Template

When adding a field, use this structure:

```yaml
new_field_name:
  type: <data_type>
  description: <what it represents>
  hint_types: [<applicable hints>]
  required: false  # new fields default to optional
  added_version: "YYYY-MM-DD"
  added_for: "<red flag that triggered addition>"
```

### New Primitive Template

When adding a primitive, include:

```yaml
NewPrimitive:
  # ─────────────────────────────────────────────────────────
  # METADATA
  # ─────────────────────────────────────────────────────────
  _meta:
    added_version: "YYYY-MM-DD"
    added_for: "<red flag that triggered addition>"
    description: "<purpose of this primitive>"

  # ─────────────────────────────────────────────────────────
  # FIELDS
  # ─────────────────────────────────────────────────────────
  field_1:
    type: ...
    description: ...
```

---

## Primitive Overview

| Primitive | Purpose | When Used |
|-----------|---------|-----------|
| **Transaction** | Core financial activity | Always |
| **Account** | Container for transactions | When account-level details matter |
| **Entity** | People, companies, trusts | When multiple parties involved |
| **Persona** | Behavioral profile | When baseline/deviation patterns needed |
| **Relationship** | Links between entities | When network structure matters |
| **Timeline** | Multi-phase simulation | When baseline + anomaly phases needed |
| **Event** | External triggers | When reactive behavior simulated |
| **Jurisdiction** | Geographic risk | When location/country matters |

---

## Primitive Definitions

### Transaction

The core unit of financial activity.

```yaml
Transaction:
  # ─────────────────────────────────────────────────────────
  # REQUIRED FIELDS
  # ─────────────────────────────────────────────────────────
  amount:
    type: float
    unit: USD
    description: Transaction value
    hint_types: [fixed, range, distribution]

  timestamp:
    type: datetime
    description: When transaction occurred
    hint_types: [fixed, range, relative]

  channel:
    type: enum
    values: [cash, wire, ACH, check, card, crypto]
    description: Payment method
    hint_types: [enum, weighted_enum]

  type:
    type: enum
    values: [deposit, withdrawal, transfer, purchase, exchange]
    description: Transaction category
    hint_types: [enum]

  # ─────────────────────────────────────────────────────────
  # PARTY FIELDS
  # ─────────────────────────────────────────────────────────
  originator:
    type: account_id | entity_id
    description: Source of funds
    hint_types: [reference, role]

  beneficiary:
    type: account_id | entity_id
    description: Destination of funds
    hint_types: [reference, role]

  # ─────────────────────────────────────────────────────────
  # OPTIONAL FIELDS
  # ─────────────────────────────────────────────────────────
  branch:
    type: string
    description: Physical location (for cash transactions)
    hint_types: [fixed, enum, reference]
    required: false

  reference:
    type: string
    description: Memo or purpose field
    hint_types: [fixed, template, sparse]
    required: false

  currency:
    type: string
    default: USD
    description: Currency code
    hint_types: [fixed, enum]
    required: false

  # ─────────────────────────────────────────────────────────
  # EXTENDED FIELDS (for specific patterns)
  # ─────────────────────────────────────────────────────────
  denomination_breakdown:
    type: object
    description: Bill counts for cash transactions
    schema:
      $20: int
      $50: int
      $100: int
    required: false
    use_case: "Small-bill deposits, denomination exchange"

  instrument:
    type: enum
    values: [currency, cashiers_check, money_order, travelers_check]
    required: false
    use_case: "Monetary instrument purchases"
```

---

### Account

Container for transactions, linked to an owner entity.

```yaml
Account:
  # ─────────────────────────────────────────────────────────
  # REQUIRED FIELDS
  # ─────────────────────────────────────────────────────────
  id:
    type: string
    description: Unique account identifier
    hint_types: [generated]

  owner:
    type: entity_id
    description: Entity that owns this account
    hint_types: [reference, role]

  type:
    type: enum
    values: [personal_checking, personal_savings, business_checking, business_savings, investment, trust]
    description: Account category
    hint_types: [enum]

  # ─────────────────────────────────────────────────────────
  # OPTIONAL FIELDS
  # ─────────────────────────────────────────────────────────
  bank:
    type: string
    description: Financial institution name
    hint_types: [fixed, reference]
    required: false

  opened_date:
    type: datetime
    description: When account was opened
    hint_types: [fixed, relative]
    required: false
    use_case: "New account burst patterns"

  branch:
    type: string
    description: Primary branch location
    hint_types: [fixed, reference]
    required: false

  status:
    type: enum
    values: [active, dormant, closed]
    default: active
    required: false
```

---

### Entity

People, companies, or trusts that participate in transactions.

```yaml
Entity:
  # ─────────────────────────────────────────────────────────
  # REQUIRED FIELDS
  # ─────────────────────────────────────────────────────────
  id:
    type: string
    description: Unique entity identifier
    hint_types: [generated]

  type:
    type: enum
    values: [person, company, trust, government]
    description: Entity category
    hint_types: [enum]

  name:
    type: string
    description: Legal name
    hint_types: [generated, template]

  # ─────────────────────────────────────────────────────────
  # COMMON FIELDS
  # ─────────────────────────────────────────────────────────
  address:
    type: string
    description: Physical address
    hint_types: [generated, fixed, shared]
    use_case: "Shared address patterns"

  phone:
    type: string
    description: Contact phone number
    hint_types: [generated, fixed, shared]
    use_case: "Shared phone patterns"

  country:
    type: string
    description: Country of residence/incorporation
    hint_types: [fixed, reference]

  # ─────────────────────────────────────────────────────────
  # COMPANY-SPECIFIC FIELDS
  # ─────────────────────────────────────────────────────────
  registered_agent:
    type: string
    description: Registered agent for company
    hint_types: [generated, shared]
    required: false
    applies_to: [company]
    use_case: "Shell company networks"

  incorporation_state:
    type: string
    description: US state or jurisdiction of incorporation
    hint_types: [fixed, enum]
    required: false
    applies_to: [company]

  incorporation_date:
    type: datetime
    description: When company was formed
    hint_types: [fixed, relative]
    required: false
    applies_to: [company]

  # ─────────────────────────────────────────────────────────
  # OWNERSHIP FIELDS
  # ─────────────────────────────────────────────────────────
  beneficial_owner:
    type: entity_id
    description: Ultimate beneficial owner
    hint_types: [reference, role]
    required: false
    use_case: "Layered ownership structures"
```

---

### Persona

Behavioral profile attached to an entity, used for baseline/deviation patterns.

```yaml
Persona:
  # ─────────────────────────────────────────────────────────
  # LINK TO ENTITY
  # ─────────────────────────────────────────────────────────
  entity_id:
    type: entity_id
    description: Entity this persona describes
    hint_types: [reference]

  # ─────────────────────────────────────────────────────────
  # OCCUPATION / INCOME
  # ─────────────────────────────────────────────────────────
  occupation:
    type: string
    description: Stated occupation
    hint_types: [fixed, enum]
    examples: ["restaurant worker", "accountant", "small business owner"]

  employer_type:
    type: enum
    values: [corporate, NPO, self_employed, government, unemployed]
    description: Type of employer
    hint_types: [enum]

  annual_income:
    type: float
    unit: USD
    description: Expected annual income
    hint_types: [fixed, range, distribution]

  income_source:
    type: enum
    values: [salary, business_revenue, investments, benefits, mixed]
    description: Primary source of income
    hint_types: [enum]

  # ─────────────────────────────────────────────────────────
  # GEOGRAPHY
  # ─────────────────────────────────────────────────────────
  residence:
    type: geography
    description: Where person lives
    hint_types: [fixed, reference]
    schema:
      city: string
      state: string
      country: string

  work_location:
    type: geography
    description: Where person works
    hint_types: [fixed, reference]

  affiliated_geography:
    type: [geography]
    description: Locations with legitimate business ties
    hint_types: [list, reference]
    use_case: "Geographic mismatch detection"

  # ─────────────────────────────────────────────────────────
  # BUSINESS ATTRIBUTES (if applicable)
  # ─────────────────────────────────────────────────────────
  business_type:
    type: string
    description: Type of business operated
    hint_types: [fixed, enum]
    required: false
    examples: ["restaurant", "retail", "construction", "consulting"]

  business_size:
    type: enum
    values: [sole_proprietor, small, medium, large]
    required: false

  expected_cash_ratio:
    type: float
    description: Expected percentage of cash transactions
    hint_types: [range]
    required: false
    use_case: "Cash ratio anomaly detection"

  # ─────────────────────────────────────────────────────────
  # EXPECTED TRANSACTION PATTERNS
  # ─────────────────────────────────────────────────────────
  expected_deposit_frequency:
    type: enum
    values: [daily, weekly, biweekly, monthly]
    description: How often deposits expected
    hint_types: [enum]

  expected_deposit_amount:
    type: float
    description: Typical deposit amount
    hint_types: [distribution]

  expected_channels:
    type: [enum]
    values: [direct_deposit, cash, check, wire]
    description: Expected payment channels
    hint_types: [weighted_enum]
```

---

### Relationship

Links between entities that form network structures.

```yaml
Relationship:
  # ─────────────────────────────────────────────────────────
  # RELATIONSHIP DEFINITION
  # ─────────────────────────────────────────────────────────
  type:
    type: enum
    values:
      - owns              # Ownership (company → company, person → company)
      - controls          # Control without ownership
      - shared_address    # Same physical address
      - shared_phone      # Same phone number
      - shared_agent      # Same registered agent
      - family            # Family relationship
      - associate         # Business/personal associate
      - transacts_with    # Regular transaction counterparty
    description: Type of relationship
    hint_types: [enum]

  from_entity:
    type: entity_id
    description: Source entity
    hint_types: [role]

  to_entity:
    type: entity_id
    description: Target entity
    hint_types: [role]

  # ─────────────────────────────────────────────────────────
  # RELATIONSHIP ATTRIBUTES
  # ─────────────────────────────────────────────────────────
  cardinality:
    type: enum
    values: [one-to-one, one-to-many, many-to-one, many-to-many]
    description: How entities relate
    hint_types: [enum]

  ownership_pct:
    type: float
    description: Ownership percentage (for owns relationships)
    hint_types: [fixed, range]
    required: false
    applies_to: [owns]

  direction:
    type: enum
    values: [unidirectional, bidirectional]
    default: unidirectional
    required: false
```

---

### Timeline

Defines simulation duration and phases for multi-phase patterns.

```yaml
Timeline:
  # ─────────────────────────────────────────────────────────
  # DURATION
  # ─────────────────────────────────────────────────────────
  total_weeks:
    type: int
    description: Total simulation duration
    hint_types: [fixed, range]

  start_date:
    type: datetime
    description: Simulation start date
    hint_types: [fixed, relative]
    required: false

  # ─────────────────────────────────────────────────────────
  # PHASES
  # ─────────────────────────────────────────────────────────
  phases:
    type: [Phase]
    description: Ordered list of simulation phases

  Phase:
    name:
      type: string
      description: Phase identifier
      examples: ["baseline", "deviation", "pre_event", "post_event", "anomaly"]

    weeks:
      type: int
      description: Duration of this phase
      hint_types: [fixed, range]

    description:
      type: string
      description: What happens in this phase
      required: false

    pattern_modifier:
      type: float
      description: Multiplier applied to baseline pattern
      hint_types: [fixed, range]
      required: false
      examples: [1.0, 5.0, 10.0]  # 1x = baseline, 5x = 5x increase
```

#### Common Phase Configurations

```yaml
# Baseline-Relative (Type 2)
phases:
  - name: "baseline"
    weeks: 12
    description: "Normal activity consistent with persona"
    pattern_modifier: 1.0
  - name: "deviation"
    weeks: 8
    description: "Suspicious activity inconsistent with persona"
    pattern_modifier: 7.0

# Temporal Anomaly (Type 5)
phases:
  - name: "baseline"
    weeks: 24
    description: "Establish normal transaction pattern"
    pattern_modifier: 1.0
  - name: "anomaly"
    weeks: 4
    description: "Sudden increase in activity"
    pattern_modifier: 10.0

# Event-Triggered (Type 6)
phases:
  - name: "pre_event"
    weeks: 4
    description: "Normal activity before trigger event"
    pattern_modifier: 1.0
  - name: "post_event"
    weeks: 2
    description: "Reactive behavior after trigger"
    pattern_modifier: null  # Different pattern entirely
```

---

### Event

External triggers that prompt reactive behavior.

```yaml
Event:
  # ─────────────────────────────────────────────────────────
  # EVENT DEFINITION
  # ─────────────────────────────────────────────────────────
  type:
    type: enum
    values:
      - OFAC_designation   # Added to OFAC SDN list
      - arrest             # Law enforcement arrest
      - indictment         # Criminal indictment
      - sanctions          # Other sanctions (EU, UN)
      - subpoena           # Legal subpoena
      - news_report        # Adverse media coverage
      - regulatory_action  # Enforcement action
    description: Type of external event
    hint_types: [enum]

  target:
    type: entity_id
    description: Entity affected by event
    hint_types: [role]

  date:
    type: datetime
    description: When event occurred
    hint_types: [fixed, relative]

  # ─────────────────────────────────────────────────────────
  # EVENT CONTEXT
  # ─────────────────────────────────────────────────────────
  source:
    type: enum
    values: [OFAC, DOJ, SEC, FinCEN, state_AG, media, foreign_gov]
    description: Source of event
    hint_types: [enum]
    required: false

  severity:
    type: enum
    values: [low, medium, high, critical]
    description: Severity level
    hint_types: [enum]
    required: false

  # ─────────────────────────────────────────────────────────
  # SIMULATION ROLE
  # ─────────────────────────────────────────────────────────
  timing:
    type: enum
    values: [trigger, reference]
    description: How event relates to simulation
    hint_types: [enum]
    notes: |
      - trigger: Event causes reactive transactions
      - reference: Event provides context but doesn't drive behavior
```

---

### Jurisdiction

Geographic and risk attributes for location-based patterns.

```yaml
Jurisdiction:
  # ─────────────────────────────────────────────────────────
  # LOCATION
  # ─────────────────────────────────────────────────────────
  country:
    type: string
    description: Country code or name
    hint_types: [fixed, reference, enum]

  region:
    type: string
    description: Sub-national region
    hint_types: [fixed, reference]
    required: false

  # ─────────────────────────────────────────────────────────
  # RISK ATTRIBUTES
  # ─────────────────────────────────────────────────────────
  risk_level:
    type: enum
    values: [low, medium, high, prohibited]
    description: Overall risk classification
    hint_types: [enum, reference]

  risk_lists:
    type: [enum]
    values:
      - FATF_grey         # FATF grey list
      - FATF_black        # FATF black list
      - OFAC_sanctioned   # OFAC comprehensive sanctions
      - secrecy_index     # Tax Justice Network secrecy index
      - high_risk_third   # High-risk third countries (EU)
    description: Which risk lists include this jurisdiction
    hint_types: [reference]

  # ─────────────────────────────────────────────────────────
  # ADDITIONAL ATTRIBUTES
  # ─────────────────────────────────────────────────────────
  secrecy_score:
    type: float
    description: Financial secrecy index score (0-100)
    hint_types: [reference]
    required: false

  has_treaty:
    type: bool
    description: Has tax information exchange treaty
    hint_types: [reference]
    required: false
```

#### Reference Data Sources

```yaml
# These are external data sources the simulation engine can query
reference_sources:
  FATF_grey_list:
    url: "https://www.fatf-gafi.org/en/countries/black-and-grey-lists.html"
    update_frequency: quarterly

  OFAC_sanctions:
    url: "https://sanctionssearch.ofac.treas.gov/"
    update_frequency: daily

  secrecy_index:
    url: "https://fsi.taxjustice.net/"
    update_frequency: annual

  high_risk_jurisdictions:
    type: derived
    combines: [FATF_grey_list, FATF_black_list, secrecy_index > 70]
```

---

## Hint Types

Hints tell downstream simulation engines how to generate concrete values.

### Hint Type Reference

| Hint Type | Description | Parameters |
|-----------|-------------|------------|
| **fixed** | Exact value to use | `value` |
| **range** | Uniform sampling | `min`, `max` |
| **distribution** | Statistical sampling | `distribution`, `mean`, `std` |
| **enum** | Choose from list | `values`, `selected` |
| **weighted_enum** | Weighted choice | `values`, `weights` |
| **reference** | Lookup from external source | `source`, `filter` |
| **generated** | System-generated (IDs, names) | `template` |
| **derived** | Computed from other params | `formula`, `depends_on` |
| **relative** | Relative to another value | `base`, `offset` |
| **shared** | Same value as another entity | `share_with` |
| **sparse** | Intentionally incomplete | `sparsity_rate` |

### Hint Type Schemas

```yaml
# Fixed value
hint:
  type: "fixed"
  value: 10000

# Range (uniform sampling)
hint:
  type: "range"
  min: 8000
  max: 9900
  distribution: "uniform"  # optional, default uniform

# Statistical distribution
hint:
  type: "distribution"
  distribution: "normal"  # normal, lognormal, exponential
  mean: 9200
  std: 400

# Enumeration
hint:
  type: "enum"
  values: ["cash", "wire", "ACH"]
  selected: "cash"  # optional pre-selected value

# Weighted enumeration
hint:
  type: "weighted_enum"
  values: ["cash", "wire", "ACH"]
  weights: [0.7, 0.2, 0.1]

# Reference lookup
hint:
  type: "reference"
  source: "FATF_grey_list"
  filter:
    region: "Caribbean"

# Generated value
hint:
  type: "generated"
  generator: "person_name"  # person_name, company_name, address, etc.

# Derived from other parameters
hint:
  type: "derived"
  formula: "baseline_amount * deviation_multiplier"
  depends_on: ["baseline_amount", "deviation_multiplier"]

# Relative to another value
hint:
  type: "relative"
  base: "event_date"
  offset: "+2 days"

# Shared with another entity
hint:
  type: "shared"
  share_with: "depositor_group_1"
  attribute: "address"

# Intentionally sparse/missing
hint:
  type: "sparse"
  sparsity_rate: 0.8  # 80% chance of being null/missing
```

---

## Primitive Combinations by Pattern

### Simple Patterns (1-2 Primitives)

| Pattern | Primitives |
|---------|------------|
| Structuring | Transaction |
| Threshold avoidance | Transaction |
| Missing info | Transaction (with sparse hints) |
| Round-dollar | Transaction |

### Moderate Patterns (3-4 Primitives)

| Pattern | Primitives |
|---------|------------|
| Occupation mismatch | Transaction, Account, Entity, Persona, Timeline |
| Shared addresses | Transaction, Account, Entity, Relationship |
| Geographic mismatch | Transaction, Account, Entity, Persona, Jurisdiction |

### Complex Patterns (5+ Primitives)

| Pattern | Primitives |
|---------|------------|
| Shell company network | Transaction, Account, Entity, Relationship, Jurisdiction |
| Event-triggered transfer | Transaction, Account, Entity, Event, Timeline |
| Full network with timeline | All primitives |

---

## Cross-Reference: Red Flag Types → Primitives

| Type | Primary Primitives | Optional Primitives |
|------|-------------------|---------------------|
| **Type 1: Transaction-Only** | Transaction | Account |
| **Type 2: Baseline-Relative** | Transaction, Account, Entity, Persona, Timeline | - |
| **Type 3: Network/Entity** | Transaction, Account, Entity, Relationship | Jurisdiction |
| **Type 4: Geographic** | Transaction, Jurisdiction | Account, Entity, Persona |
| **Type 5: Temporal** | Transaction, Account, Timeline | Entity, Persona |
| **Type 6: Event-Triggered** | Transaction, Entity, Event, Timeline | Account |
| **Type 7: Real-World** | Entity, Relationship | All others |

---

## Change Log

Track model evolution as new primitives and fields are added.

| Date | Change Type | Element | Description | Triggered By |
|------|-------------|---------|-------------|--------------|
| 2026-02-19 | Initial | All | Initial data model with 8 primitives | System design |

### Pending Extensions

Track proposed extensions awaiting implementation:

| Proposed | Element | Description | Status |
|----------|---------|-------------|--------|
| - | - | - | - |

---

## References

- [[Red_flag_types|Red Flag Taxonomy]] - Type definitions and examples
- [[red_flag_specifier_agent|Specifier Agent]] - First-stage agent (structure/constraints)
- [[red_flag_seeder_agent|Seeder Agent]] - Second-stage agent (distributions/values)
- [[simulation_techniques|Simulation Techniques]] - Reference for Seeder Agent
- [[LLM-Based AML Transaction Simulation - Research Notes|Research Notes]] - Overall system architecture
