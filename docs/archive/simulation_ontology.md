# Simulation Ontology

> **Purpose:** Domain knowledge for the Simulator Agent. Defines entity types, relationships, constraints, and generation order to enable ontology-driven simulation.
>
> **Consumed by:** [[red_flag_simulator_agent|Simulator Agent]] (LLM with Tools)
>
> **Last Updated:** 2026-02-23

---

## Overview

The ontology makes domain knowledge explicit for the Simulator:
- **Entity relationships** — Person HAS Account, Account CONTAINS Transactions
- **Cardinalities** — Person can have MANY Accounts (1:N)
- **Constraints** — Transaction timestamp must be after Account opening date
- **Generation order** — Create Entity → Account → Transaction (dependency-derived)

This ensures the Simulator produces valid, internally consistent data without requiring LLM reasoning.

---

## Entity Definitions

### Entity (Abstract Base)

The abstract base type for all actors in the simulation.

```yaml
Entity:
  abstract: true
  subtypes: [Person, Company, Trust]

  common_attributes:
    - id: uuid                    # Unique identifier
    - name: string                # Display name
    - created_date: date          # When entity came into existence
    - jurisdiction: Jurisdiction  # Legal jurisdiction

  relationships:
    - HAS Account[] (1:N)         # Entity can have multiple accounts
    - PART_OF Network (0:N)       # Entity may participate in networks
```

### Person

Individual human actors.

```yaml
Person:
  extends: Entity

  attributes:
    - first_name: string          # Given name
    - last_name: string           # Family name
    - date_of_birth: date         # DOB for age calculations
    - ssn_last4: string           # Last 4 digits (synthetic)
    - address: Address            # Residential address
    - occupation: string          # Job title/profession
    - employer: string            # Employer name (optional)
    - income_bracket: enum        # [low, medium, high, very_high]
    - pep_status: bool            # Politically Exposed Person flag
    - nationality: string         # ISO country code

  relationships:
    - HAS Baseline (1:1)          # Behavioral baseline (required)
    - EMPLOYED_BY Company (0:1)   # Optional employment link
    - RELATED_TO Person[] (0:N)   # Family/associate relationships

  generation:
    faker_provider: "person"
    locale: ["en_US", "en_GB"]    # Locale for name generation
```

### Company

Business entities including shell companies.

```yaml
Company:
  extends: Entity

  attributes:
    - legal_name: string          # Official registered name
    - trade_name: string          # DBA (doing business as)
    - registration_number: string # Business registration ID
    - registration_date: date     # Date of incorporation
    - company_type: enum          # [llc, corporation, partnership, sole_prop, shell]
    - industry: string            # NAICS/SIC code or description
    - employee_count: int         # Number of employees
    - annual_revenue: currency    # Reported annual revenue
    - registered_address: Address # Legal address
    - operating_address: Address  # Physical operations (may differ)
    - beneficial_owner: Entity    # UBO (may be Person or another Company)

  relationships:
    - OWNED_BY Entity (N:1)       # Beneficial ownership
    - SUBSIDIARY_OF Company (0:1) # Parent company
    - HAS_SUBSIDIARY Company[] (0:N)

  constraints:
    - if company_type == "shell": employee_count <= 2
    - registration_date <= created_date

  generation:
    faker_provider: "company"
```

### Trust

Legal trust structures.

```yaml
Trust:
  extends: Entity

  attributes:
    - trust_name: string          # Legal name of trust
    - trust_type: enum            # [revocable, irrevocable, charitable, business]
    - formation_date: date        # When trust was created
    - trustee: Entity             # Managing trustee
    - beneficiaries: Entity[]     # Trust beneficiaries
    - settlor: Entity             # Trust creator

  relationships:
    - MANAGED_BY Entity (N:1)     # Trustee relationship
    - BENEFITS Entity[] (1:N)     # Beneficiary relationships

  generation:
    faker_provider: "company"     # Use company name patterns
```

---

## Account Definition

Financial accounts held at institutions.

```yaml
Account:
  attributes:
    - id: uuid                    # Unique account identifier
    - account_number: string      # Bank account number (synthetic)
    - account_type: enum          # [checking, savings, money_market, brokerage, investment]
    - currency: string            # ISO currency code (USD, EUR, etc.)
    - opened_date: date           # Account opening date
    - closed_date: date           # Account closure date (optional)
    - status: enum                # [active, dormant, closed, frozen]
    - balance: currency           # Current balance (computed)
    - average_balance: currency   # Average monthly balance
    - credit_limit: currency      # For credit accounts (optional)

  relationships:
    - OWNED_BY Entity (N:1)       # Required - account holder
    - HELD_AT FinancialInstitution (N:1)  # Required - bank/institution
    - IN Jurisdiction (N:1)       # Required - account jurisdiction
    - HAS Transaction[] (1:N)     # Transactions on this account
    - LINKED_TO Account[] (0:N)   # Linked accounts (transfers)

  constraints:
    - opened_date <= first_transaction_date
    - if status == "closed": closed_date IS NOT NULL
    - currency matches institution.supported_currencies

  generation:
    account_number_format: "XXXX-XXXX-XXXX"  # Pattern for synthetic numbers
```

---

## Transaction Definition

Financial transactions between accounts.

```yaml
Transaction:
  attributes:
    - id: uuid                    # Unique transaction identifier
    - reference_number: string    # Bank reference (synthetic)
    - amount: currency            # Transaction amount (positive)
    - currency: string            # ISO currency code
    - timestamp: datetime         # When transaction occurred
    - channel: enum               # [branch, atm, wire, ach, mobile, online, cash]
    - direction: enum             # [credit, debit]
    - transaction_type: enum      # [deposit, withdrawal, transfer, payment, fee]
    - description: string         # Transaction memo/description
    - location: Location          # Where transaction occurred (optional)
    - counterparty_name: string   # Name on other side (optional)
    - counterparty_account: string # External account (optional)
    - status: enum                # [pending, completed, failed, reversed]

  relationships:
    - FROM Account (N:1)          # Source account (required, or entity for cash)
    - TO Account (N:1)            # Destination account (optional for cash out)
    - INITIATED_BY Entity (N:1)   # Who initiated (may differ from account owner)
    - PART_OF Network (0:1)       # Network membership (for red flag patterns)

  constraints:
    - timestamp >= from_account.opened_date
    - timestamp >= to_account.opened_date (if to_account exists)
    - if channel == "cash": location IS NOT NULL
    - if transaction_type == "transfer": to_account IS NOT NULL

  generation:
    reference_format: "TXN-YYYYMMDD-XXXXXX"
```

---

## Baseline Definition

Behavioral baseline for entities (primarily Persons).

```yaml
Baseline:
  description: >
    Expected transaction patterns for an entity, used to determine
    what constitutes "normal" vs "anomalous" behavior.

  attributes:
    - id: uuid
    - entity_id: uuid             # Link to entity
    - period_start: date          # Baseline measurement start
    - period_end: date            # Baseline measurement end

    # Amount distributions
    - typical_deposit_amount: Distribution  # Normal deposit amounts
    - typical_withdrawal_amount: Distribution
    - typical_transfer_amount: Distribution

    # Frequency distributions
    - monthly_deposit_count: Distribution   # Expected monthly counts
    - monthly_withdrawal_count: Distribution
    - monthly_transfer_count: Distribution

    # Channel preferences
    - preferred_channels: WeightedEnum      # [branch: 0.3, atm: 0.5, ...]

    # Temporal patterns
    - active_days: enum[]         # [monday, tuesday, ...]
    - active_hours: TimeRange     # Typical transaction hours

    # Geographic patterns
    - typical_locations: Location[]
    - travel_frequency: enum      # [rare, occasional, frequent]

  relationships:
    - FOR Entity (1:1)            # One baseline per entity

  constraints:
    - period_end >= period_start
    - sum(preferred_channels.weights) == 1.0

  generation:
    derived_from: "persona_type"  # Link to persona for generation
```

---

## Network Definition

Transaction network structure connecting entities.

```yaml
Network:
  description: >
    Represents a connected set of entities and transactions forming
    a suspicious pattern (e.g., structuring ring, layering chain).

  attributes:
    - id: uuid
    - network_type: enum          # Matches pattern_type from Specifier
    - topology: enum              # [funnel, fan_out, chain, hub_spoke,
                                  #  shell_cascade, round_trip, bipartite]
    - created_for: string         # Red flag this network represents

    # Topology parameters
    - node_count: int             # Total entities in network
    - edge_count: int             # Total relationships/transactions
    - depth: int                  # For hierarchical topologies
    - branching_factor: float     # Average edges per node

    # Temporal properties
    - temporal_constraint: enum   # [parallel, sequential, clustered, random]
    - active_window: DateRange    # When network is active

  relationships:
    - CONTAINS Entity[] as nodes (1:N)    # Entities in network
    - CONTAINS Relationship[] as edges (1:N)  # Connections between entities
    - GENERATES Transaction[] (1:N)       # Transactions from this network

  constraints:
    - if topology == "funnel": count(sinks) == 1
    - if topology == "fan_out": count(sources) == 1
    - if topology == "chain": edges form linear path (no branches)
    - if topology == "round_trip": edges form cycle
```

---

## Supporting Types

### Jurisdiction

```yaml
Jurisdiction:
  attributes:
    - code: string                # ISO 3166-1 alpha-2
    - name: string                # Full country/region name
    - risk_level: enum            # [low, medium, high, very_high]
    - is_fatf_greylist: bool      # FATF monitoring list
    - is_ofac_sanctioned: bool    # US sanctions list
    - is_tax_haven: bool          # Known tax haven
    - is_secrecy_jurisdiction: bool
```

### FinancialInstitution

```yaml
FinancialInstitution:
  attributes:
    - id: uuid
    - name: string                # Bank/institution name
    - swift_code: string          # SWIFT/BIC code
    - institution_type: enum      # [commercial_bank, credit_union,
                                  #  investment_bank, money_service, crypto_exchange]
    - jurisdiction: Jurisdiction
    - supported_currencies: string[]
    - risk_rating: enum           # [low, medium, high]
```

### Address

```yaml
Address:
  attributes:
    - street_line_1: string
    - street_line_2: string
    - city: string
    - state_province: string
    - postal_code: string
    - country: string             # ISO 3166-1 alpha-2

  generation:
    faker_provider: "address"
    allow_shared: true            # Multiple entities can share address (smurfing)
```

### Location

```yaml
Location:
  attributes:
    - type: enum                  # [branch, atm, merchant, online, mobile]
    - name: string                # Location name (optional)
    - address: Address            # Physical address (if applicable)
    - coordinates: [lat, lon]     # GPS coordinates (optional)
```

### Distribution

```yaml
Distribution:
  description: >
    Representation of a probability distribution for sampling.
    Populated by the Seeder Agent.

  attributes:
    - family: enum                # [normal, lognormal, uniform, poisson,
                                  #  exponential, pareto, categorical,
                                  #  truncated_normal, truncated_lognormal]
    - parameters: dict            # Family-specific parameters
    - truncation: [lower, upper]  # Optional bounds

  examples:
    - family: "lognormal"
      parameters: {mu: 9.1, sigma: 0.15}
      truncation: [5000, 9999]

    - family: "poisson"
      parameters: {lambda: 6}
```

---

## Relationship Types

### Ownership Relationships

| Relationship | From | To | Cardinality | Description |
|--------------|------|-----|-------------|-------------|
| `OWNED_BY` | Account | Entity | N:1 | Account ownership |
| `OWNED_BY` | Company | Entity | N:1 | Beneficial ownership |
| `SUBSIDIARY_OF` | Company | Company | N:1 | Corporate hierarchy |
| `MANAGED_BY` | Trust | Entity | N:1 | Trustee relationship |
| `BENEFITS` | Trust | Entity[] | 1:N | Beneficiary relationship |

### Account Relationships

| Relationship | From | To | Cardinality | Description |
|--------------|------|-----|-------------|-------------|
| `HAS` | Entity | Account[] | 1:N | Entity has accounts |
| `HELD_AT` | Account | FinancialInstitution | N:1 | Where account is held |
| `IN` | Account | Jurisdiction | N:1 | Account jurisdiction |
| `LINKED_TO` | Account | Account[] | N:M | Linked/joint accounts |

### Transaction Relationships

| Relationship | From | To | Cardinality | Description |
|--------------|------|-----|-------------|-------------|
| `FROM` | Transaction | Account | N:1 | Source of funds |
| `TO` | Transaction | Account | N:1 | Destination of funds |
| `INITIATED_BY` | Transaction | Entity | N:1 | Who initiated |
| `PART_OF` | Transaction | Network | N:1 | Network membership |

### Network Relationships

| Relationship | From | To | Cardinality | Description |
|--------------|------|-----|-------------|-------------|
| `CONTAINS` (nodes) | Network | Entity[] | 1:N | Entities in network |
| `CONTAINS` (edges) | Network | Relationship[] | 1:N | Connections |
| `GENERATES` | Network | Transaction[] | 1:N | Resulting transactions |

### Entity Relationships

| Relationship | From | To | Cardinality | Description |
|--------------|------|-----|-------------|-------------|
| `RELATED_TO` | Person | Person[] | N:M | Family/associate |
| `EMPLOYED_BY` | Person | Company | N:1 | Employment |
| `FOR` | Baseline | Entity | 1:1 | Behavioral baseline |
| `PART_OF` | Entity | Network | N:M | Network participation |

---

## Constraint Rules

### Temporal Constraints

```yaml
temporal_constraints:
  - name: "transaction_after_account_open"
    rule: "transaction.timestamp >= transaction.from_account.opened_date"
    error: "Transaction cannot occur before account was opened"

  - name: "transaction_after_destination_open"
    rule: "transaction.timestamp >= transaction.to_account.opened_date"
    applies_when: "transaction.to_account IS NOT NULL"
    error: "Transaction cannot occur before destination account was opened"

  - name: "chain_temporal_ordering"
    rule: "if network.topology == 'chain': t(hop_i) < t(hop_{i+1})"
    error: "Chain topology requires sequential timestamps"

  - name: "entity_before_account"
    rule: "account.opened_date >= account.owner.created_date"
    error: "Account cannot exist before owning entity"

  - name: "baseline_period_valid"
    rule: "baseline.period_end >= baseline.period_start"
    error: "Baseline period end must be after start"
```

### Referential Integrity

```yaml
referential_integrity:
  - name: "transaction_account_exists"
    rule: "transaction.from_account MUST exist in accounts"
    error: "Transaction references non-existent source account"

  - name: "account_owner_exists"
    rule: "account.owner MUST exist in entities"
    error: "Account references non-existent owner"

  - name: "network_nodes_exist"
    rule: "ALL network.nodes MUST exist in entities"
    error: "Network references non-existent entity"

  - name: "subsidiary_parent_exists"
    rule: "company.subsidiary_of MUST exist in companies"
    applies_when: "company.subsidiary_of IS NOT NULL"
    error: "Subsidiary references non-existent parent"
```

### Cardinality Constraints

```yaml
cardinality_constraints:
  - name: "funnel_single_sink"
    rule: "if network.topology == 'funnel': count(sinks) == 1"
    error: "Funnel topology must have exactly one sink"

  - name: "fan_out_single_source"
    rule: "if network.topology == 'fan_out': count(sources) == 1"
    error: "Fan-out topology must have exactly one source"

  - name: "chain_linear_path"
    rule: "if network.topology == 'chain': edges form linear path"
    error: "Chain topology cannot have branches"

  - name: "round_trip_cyclic"
    rule: "if network.topology == 'round_trip': edges form cycle"
    error: "Round-trip topology must return to origin"

  - name: "baseline_per_entity"
    rule: "count(baselines WHERE entity_id == entity.id) <= 1"
    error: "Entity cannot have multiple baselines"
```

### Amount Propagation Rules

```yaml
amount_propagation:
  - name: "chain_amount_decay"
    rule: "if network.topology == 'chain': amount[i+1] <= amount[i] * (1 - decay_rate)"
    parameters:
      decay_rate: "from seeded_contract.network.amount_decay"
    rationale: "Simulate transaction fees through layering chain"

  - name: "funnel_aggregation"
    rule: "if network.topology == 'funnel': sum(incoming_amounts) == outgoing_amount ± tolerance"
    parameters:
      tolerance: 0.01  # Allow 1% variance
    rationale: "Aggregation should roughly preserve total amount"

  - name: "round_trip_partial_return"
    rule: "if network.topology == 'round_trip': final_amount <= initial_amount * (1 - total_fees)"
    parameters:
      total_fees: "accumulated from all hops"
    rationale: "Round-trip loses value to fees"
```

### Business Logic Constraints

```yaml
business_logic:
  - name: "shell_company_characteristics"
    rule: "if company.company_type == 'shell': employee_count <= 2 AND annual_revenue is minimal"
    error: "Shell companies should have minimal operations"

  - name: "structuring_threshold"
    rule: "if red_flag contains 'structuring': all amounts < reporting_threshold"
    parameters:
      reporting_threshold: 10000  # USD CTR threshold
    rationale: "Structuring explicitly avoids threshold"

  - name: "cash_requires_location"
    rule: "if transaction.channel == 'cash': transaction.location IS NOT NULL"
    error: "Cash transactions must have a physical location"

  - name: "wire_requires_counterparty"
    rule: "if transaction.channel == 'wire': transaction.counterparty_name IS NOT NULL"
    error: "Wire transfers must identify counterparty"
```

---

## Generation Order

The Simulator generates entities in **dependency order** derived from the relationship graph.

### Dependency Graph

```
┌─────────────────────────────────────────────────────────────────────┐
│  DEPENDENCY GRAPH (Topological Sort)                                 │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  Level 0: No dependencies                                           │
│  ┌────────────────┐  ┌────────────────┐  ┌────────────────┐        │
│  │  Jurisdiction  │  │FinancialInst.  │  │    Persona     │        │
│  └────────────────┘  └────────────────┘  └────────────────┘        │
│           │                  │                   │                   │
│           ▼                  ▼                   ▼                   │
│  Level 1: Depend on Level 0                                         │
│  ┌────────────────────────────────────────────────────────┐        │
│  │                      ENTITIES                          │        │
│  │         (Person, Company, Trust)                       │        │
│  │    - Uses Persona for behavioral traits                │        │
│  │    - Uses Jurisdiction for legal location              │        │
│  └────────────────────────────────────────────────────────┘        │
│                          │                                          │
│                          ▼                                          │
│  Level 2: Depend on Entities                                        │
│  ┌────────────────┐  ┌────────────────┐                            │
│  │    Baseline    │  │    Network     │                            │
│  │  (for Person)  │  │  (structure)   │                            │
│  └────────────────┘  └────────────────┘                            │
│           │                  │                                      │
│           ▼                  ▼                                      │
│  Level 3: Depend on Entities + Network                             │
│  ┌────────────────────────────────────────────────────────┐        │
│  │                      ACCOUNTS                          │        │
│  │    - Linked to Entities as owners                      │        │
│  │    - Held at FinancialInstitution                      │        │
│  │    - Network nodes may need accounts                   │        │
│  └────────────────────────────────────────────────────────┘        │
│                          │                                          │
│                          ▼                                          │
│  Level 4: Depend on Accounts + Network                             │
│  ┌────────────────────────────────────────────────────────┐        │
│  │                    TRANSACTIONS                        │        │
│  │    - FROM/TO Accounts                                  │        │
│  │    - Follow Network edges if applicable                │        │
│  │    - Amounts from Seeded distributions                 │        │
│  └────────────────────────────────────────────────────────┘        │
│                          │                                          │
│                          ▼                                          │
│  Level 5: Depend on Transactions                                    │
│  ┌────────────────────────────────────────────────────────┐        │
│  │                    TIMESTAMPS                          │        │
│  │    - Apply temporal distribution                       │        │
│  │    - Enforce ordering constraints (chains)             │        │
│  │    - Validate against account open dates               │        │
│  └────────────────────────────────────────────────────────┘        │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

### Generation Sequence

```yaml
generation_sequence:
  - step: 1
    name: "Reference Data"
    entities: [Jurisdiction, FinancialInstitution]
    source: "Static configuration or seeded contract"

  - step: 2
    name: "Personas"
    entities: [Persona]
    source: "Seeded contract behavioral specifications"
    notes: "Only if baselines needed"

  - step: 3
    name: "Entities"
    entities: [Person, Company, Trust]
    depends_on: [Jurisdiction, Persona]
    source: "Sample counts from seeded contract, attributes from Faker"

  - step: 4
    name: "Network Structure"
    entities: [Network]
    depends_on: [Entity]
    source: "Topology from seeded contract, assign entities to roles"
    notes: "Only if network.required == true"

  - step: 5
    name: "Baselines"
    entities: [Baseline]
    depends_on: [Entity, Persona]
    source: "Derive from persona + seeded distributions"
    notes: "One per Person entity"

  - step: 6
    name: "Accounts"
    entities: [Account]
    depends_on: [Entity, FinancialInstitution, Jurisdiction]
    source: "Sample per entity from seeded contract"

  - step: 7
    name: "Transactions"
    entities: [Transaction]
    depends_on: [Account, Network]
    source: "Generate along network edges or per-entity behavior"
    notes: "Amounts sampled, timestamps TBD"

  - step: 8
    name: "Timestamps"
    entities: []  # Modifies existing transactions
    depends_on: [Transaction, Network]
    source: "Apply temporal distribution, enforce constraints"
```

---

## Tool Mapping

The [[red_flag_simulator_agent|Simulator Agent]] orchestrates tools that map to ontology entities. This section documents the mapping between ontology concepts and Simulator tools.

### Entity → Tool Mapping

| Ontology Entity | Tool | Notes |
|-----------------|------|-------|
| Person, Company, Trust | `create_entities(specs)` | Uses Faker for realistic attributes |
| Account | `create_accounts(entity_ids, specs)` | Links to entities, generates account numbers |
| Transaction | `create_transaction(from, to, ...)` | Creates single transaction record |
| Network | `create_network_topology(type, params)` | Builds node/edge structure |
| Baseline | `create_entities(specs)` | Embedded in entity attributes |
| Distribution | `sample_distribution(family, params, count)` | Samples values from statistical family |

### Constraint → Validation Mapping

| Constraint Category | Enforced By |
|---------------------|-------------|
| Temporal constraints | `validate_constraints(data)` |
| Referential integrity | `validate_constraints(data)` |
| Cardinality constraints | `validate_constraints(data)` + `create_network_topology` |
| Amount propagation rules | LLM orchestration logic |
| Business logic | `validate_constraints(data)` |

### Generation Order → Tool Sequence

The dependency graph in this ontology informs the Simulator Agent's tool calling order:

```
Level 0: set_random_seed(hash(contract))
Level 1: create_network_topology (if required)
Level 2: create_entities (assign to network roles if applicable)
Level 3: create_accounts (link to entities)
Level 4: sample_distribution (for amounts, delays)
Level 5: create_transaction (for each transaction)
Level 6: apply_temporal_pattern (adjust timestamps)
Level 7: validate_constraints (final check)
```

---

## Validation Rules for Simulator

### Pre-Generation Validation

Before generating data, validate the seeded contract:

```yaml
pre_validation:
  - check: "required_primitives"
    rule: "seeded_contract.primitives is not empty"
    error: "Seeded contract must specify at least one primitive"

  - check: "distribution_completeness"
    rule: "ALL parameters have distribution.family specified"
    error: "All parameters must have distribution families"

  - check: "network_consistency"
    rule: "if network.required: topology is specified"
    error: "Network required but no topology specified"

  - check: "temporal_consistency"
    rule: "seeded_contract.parameters contains timestamp distribution"
    error: "Timestamp distribution required for transactions"
```

### Post-Generation Validation

After generating data, validate outputs:

```yaml
post_validation:
  - check: "referential_integrity"
    rule: "ALL foreign keys resolve to existing records"

  - check: "temporal_ordering"
    rule: "ALL temporal constraints satisfied"

  - check: "cardinality_compliance"
    rule: "ALL cardinality constraints satisfied"

  - check: "amount_bounds"
    rule: "ALL amounts within specified truncation bounds"

  - check: "network_topology"
    rule: "Generated network matches specified topology"
```

---

## Output Schema

The Simulator produces structured output files:

### entities.csv

```csv
id,entity_type,name,jurisdiction,created_date,attributes_json
uuid-1,Person,"John Smith",US,2020-01-15,"{\"dob\":\"1985-03-22\",\"occupation\":\"Accountant\"}"
uuid-2,Company,"Acme LLC",US,2018-06-01,"{\"industry\":\"Consulting\",\"employees\":5}"
```

### accounts.csv

```csv
id,account_number,owner_id,institution_id,account_type,currency,opened_date,status
uuid-a1,XXXX-1234-5678,uuid-1,bank-1,checking,USD,2020-02-01,active
uuid-a2,XXXX-2345-6789,uuid-2,bank-1,business_checking,USD,2018-07-15,active
```

### transactions.csv

```csv
id,reference,from_account_id,to_account_id,amount,currency,channel,timestamp,type,network_id
txn-1,TXN-20260115-000001,uuid-a1,,9500.00,USD,cash,2026-01-15T10:30:00Z,deposit,net-1
txn-2,TXN-20260116-000001,uuid-a1,,9200.00,USD,cash,2026-01-16T14:15:00Z,deposit,net-1
```

### network.json

```json
{
  "id": "net-1",
  "topology": "funnel",
  "pattern_type": "aggregation",
  "red_flag": "Multiple cash deposits under $10K within 5 days",
  "nodes": [
    {"id": "uuid-1", "role": "depositor"},
    {"id": "uuid-2", "role": "depositor"},
    {"id": "uuid-3", "role": "aggregator"}
  ],
  "edges": [
    {"from": "uuid-1", "to": "uuid-3", "relationship": "transfers_to"},
    {"from": "uuid-2", "to": "uuid-3", "relationship": "transfers_to"}
  ],
  "temporal_constraint": "clustered"
}
```

### baselines.csv

```csv
entity_id,typical_deposit_amount_mu,typical_deposit_amount_sigma,monthly_deposit_count_lambda,preferred_channels
uuid-1,9.1,0.15,6,"{\"cash\":0.8,\"branch\":0.2}"
```

---

## Extension Protocol

### Adding New Entity Types

When the simulation requires entity types not in this ontology:

1. **Identify the gap** — What entity is missing?
2. **Define attributes** — What properties does it have?
3. **Define relationships** — How does it connect to existing entities?
4. **Update generation order** — Where does it fit in the dependency graph?
5. **Add constraints** — What rules must it follow?
6. **Update this file** — Document the addition

### Adding New Relationship Types

1. **Define the relationship** — Name, from/to types, cardinality
2. **Add to relationship table** — Include description
3. **Update constraints** — Any integrity rules?
4. **Update generation order** — Does this create new dependencies?

---

## Change Log

| Date | Change | Triggered By |
|------|--------|--------------|
| 2026-02-23 | Added Tool Mapping section | Simulator redesign to LLM + Tools |
| | Updated "Consumed by" to Simulator Agent | Architecture decision |
| | Added wikilinks to references | Cross-reference consistency |
| 2026-02-22 | Initial ontology creation | System design v4 |
| | Entity definitions: Person, Company, Trust, Account, Transaction | Core requirements |
| | Baseline and Network definitions | Behavioral/pattern support |
| | Supporting types: Jurisdiction, FinancialInstitution, Address | Reference data |
| | Constraint rules: temporal, referential, cardinality, amount | Data integrity |
| | Generation order with dependency graph | Simulator requirements |
| | Output schema: CSV and JSON formats | Export specifications |

---

## References

- [[red_flag_data_model]] — Primitive definitions used by Specifier
- [[simulation_techniques]] — Distribution families used by Seeder
- [[red_flag_seeder_agent]] — Produces seeded contracts consumed by Simulator
- [[red_flag_simulator_agent]] — Simulator Agent that consumes this ontology
- [[agentic_system_design]] — Overall system architecture
- **AML-Sim** — Network topology patterns
- **FATF Guidelines** — Jurisdiction risk classifications
