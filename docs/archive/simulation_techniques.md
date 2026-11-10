# Simulation Techniques Reference

**Related:** [[red_flag_seeder_agent|Seeder Agent Design]] | [[red_flag_data_model|Data Model]]

---

## Overview

This document is the **knowledge base** for the Red Flag Seeder Agent. It contains simulation techniques - distribution families, sampling patterns, and network topologies - that the Seeder uses to transform contract schemas into fully-seeded contracts ready for simulation.

> [!important] Evolving Repository
> This techniques file is **not static**. When the Seeder Agent encounters a parameter type not covered by existing techniques, it proposes new techniques for user approval. Upon acceptance, new techniques are added here. The repository grows as diverse red flags are processed.

### Design Principles

1. **Technique-first**: Each technique has clear `use_when` criteria
2. **Evolvable**: New techniques are added as gaps are discovered
3. **Source-tracked**: Techniques cite their origin (paper, domain heuristic, etc.)
4. **Parameterized**: Each technique specifies configurable parameters

---

## Technique Extension Protocol

When the Seeder Agent identifies a gap in available techniques:

```
┌─────────────────────────────────────────────────────────────────┐
│  TECHNIQUE EXTENSION WORKFLOW                                    │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  1. DETECT GAP                                                   │
│     Parameter semantic doesn't match any known technique        │
│     └─→ "geographic_concentration" not covered                  │
│     └─→ "reputation_score" not covered                          │
│                                                                  │
│  2. PROPOSE TECHNIQUE                                            │
│     Suggest distribution/sampling approach:                     │
│     └─→ Distribution family                                     │
│     └─→ Parameters                                              │
│     └─→ Rationale                                               │
│                                                                  │
│  3. USER APPROVAL                                                │
│     User selects or refines proposal                            │
│                                                                  │
│  4. UPDATE TECHNIQUES FILE                                       │
│     Add new technique to this file:                             │
│     └─→ Add to appropriate section                              │
│     └─→ Include source attribution                              │
│     └─→ Update Change Log                                       │
│                                                                  │
│  5. CONTINUE SEEDING                                             │
│     Use newly added technique for current contract              │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### New Technique Template

```yaml
- technique_name:
    use_when: "<criteria for when to apply>"
    parameters:
      - param1: {type: "...", description: "..."}
      - param2: {type: "...", description: "..."}
    example: "<concrete example>"
    rationale: "<why this technique works>"
    source: "<origin: paper/heuristic/domain>"
    added_version: "YYYY-MM-DD"
    added_for: "<red flag that triggered addition>"
```

---

## Distribution Families

### Amounts

#### Lognormal
```yaml
- lognormal:
    use_when: "Financial amounts, right-skewed distributions"
    parameters:
      - mu: {type: "float", description: "Log-mean (ln of median)"}
      - sigma: {type: "float", description: "Log-std deviation (spread)"}
    example: "General transaction amounts: μ=7.5 (~$1,800), σ=1.2"
    rationale: "Financial amounts are naturally right-skewed; most small, few large"
    source: "Domain heuristic - standard in financial modeling"
```

#### Truncated Lognormal
```yaml
- truncated_lognormal:
    use_when: "Amounts constrained by threshold (structuring)"
    parameters:
      - mu: {type: "float", description: "Log-mean"}
      - sigma: {type: "float", description: "Log-std deviation"}
      - lower: {type: "float", description: "Minimum amount"}
      - upper: {type: "float", description: "Maximum amount (threshold)"}
    example: "Structuring under $10K: μ=9.13 (~$9,200), σ=0.04, upper=9999"
    rationale: "Amounts cluster just below reporting threshold"
    source: "FATF structuring indicators"
```

#### Pareto
```yaml
- pareto:
    use_when: "Heavy-tailed distributions, large outliers expected"
    parameters:
      - alpha: {type: "float", description: "Shape parameter (tail heaviness)"}
      - x_m: {type: "float", description: "Scale parameter (minimum value)"}
    example: "High-value transfers: α=1.5, x_m=50000"
    rationale: "Power-law tail captures rare large transactions"
    source: "AgentX paper"
```

#### Bimodal Mixture
```yaml
- bimodal_mixture:
    use_when: "Two distinct amount populations (e.g., deposits vs withdrawals)"
    parameters:
      - dist1: {type: "distribution", description: "First component"}
      - dist2: {type: "distribution", description: "Second component"}
      - weight1: {type: "float", description: "Proportion from dist1"}
    example: "Small deposits + large withdrawals: mix of lognormal(6,0.5) and lognormal(9,0.3)"
    rationale: "Some patterns show distinct transaction clusters"
    source: "Domain heuristic"
```

---

### Counts

#### Poisson
```yaml
- poisson:
    use_when: "Transaction counts, rare events with known average rate"
    parameters:
      - lambda: {type: "float", description: "Expected count (rate)"}
    example: "Deposits per week: λ=6"
    rationale: "Standard for count data when mean ≈ variance"
    source: "Domain heuristic"
```

#### Negative Binomial
```yaml
- negative_binomial:
    use_when: "Overdispersed counts (variance > mean)"
    parameters:
      - r: {type: "float", description: "Number of successes"}
      - p: {type: "float", description: "Success probability"}
    example: "Transaction bursts: r=3, p=0.3"
    rationale: "Handles clustering and overdispersion in count data"
    source: "AML-Sim paper"
```

#### Geometric
```yaml
- geometric:
    use_when: "Number of attempts/hops until success/termination"
    parameters:
      - p: {type: "float", description: "Probability of stopping at each step"}
      - min: {type: "int", description: "Minimum count"}
    example: "Layering chain length: p=0.3, min=3"
    rationale: "Models 'how many hops until detection/extraction'"
    source: "Domain heuristic"
```

---

### Timing

#### Clustered Uniform
```yaml
- clustered_uniform:
    use_when: "Bursts of activity within time windows"
    parameters:
      - window_start: {type: "datetime", description: "Window start"}
      - window_end: {type: "datetime", description: "Window end"}
      - cluster_factor: {type: "float", description: "0=uniform, 1=highly clustered"}
      - n_clusters: {type: "int", description: "Number of activity bursts"}
    example: "5-day structuring: cluster_factor=0.3, n_clusters=2"
    rationale: "Suspicious activity often occurs in bursts, not uniformly"
    source: "FATF temporal indicators"
```

#### Exponential Inter-Arrival
```yaml
- exponential_inter_arrival:
    use_when: "Random inter-transaction times (memoryless)"
    parameters:
      - lambda: {type: "float", description: "Rate (transactions per time unit)"}
    example: "Rapid layering: λ=0.5 (2 transactions/hour average)"
    rationale: "Memoryless process, constant hazard rate"
    source: "AgentX paper"
```

#### Business Hours
```yaml
- business_hours:
    use_when: "Transactions constrained to business operating hours"
    parameters:
      - start_hour: {type: "int", description: "Business start (0-23)"}
      - end_hour: {type: "int", description: "Business end (0-23)"}
      - weekend_probability: {type: "float", description: "Probability of weekend activity"}
    example: "Restaurant: start=10, end=22, weekend_prob=0.8"
    rationale: "Cash-intensive businesses have characteristic operating patterns"
    source: "Domain heuristic"
```

#### After-Hours Spike
```yaml
- after_hours_spike:
    use_when: "Suspicious after-hours or weekend activity"
    parameters:
      - normal_hours_weight: {type: "float", description: "Weight for business hours"}
      - after_hours_weight: {type: "float", description: "Weight for after hours"}
    example: "Unusual ATM activity: normal=0.3, after=0.7"
    rationale: "Red flag when activity spikes outside normal operating times"
    source: "FATF temporal indicators"
```

---

## Sampling Patterns

### Structuring (Threshold Avoidance)
```yaml
- threshold_avoidance:
    use_when: "Amounts deliberately kept below reporting threshold"
    implementation:
      amount_distribution: "truncated_lognormal"
      amount_params:
        mu: "log(threshold * 0.92)"  # Center at 92% of threshold
        sigma: 0.05                   # Tight clustering
        upper: "threshold - 1"        # Never exceed
      timing: "clustered_uniform"
      timing_params:
        window_days: 5
        cluster_factor: 0.4
    indicators:
      - "Multiple transactions just under threshold"
      - "Same-day or consecutive-day deposits"
      - "Round or near-round amounts"
    source: "FATF structuring indicators"
```

### Layering (Rapid Movement)
```yaml
- rapid_movement:
    use_when: "Quick transfers through multiple accounts to obscure origin"
    implementation:
      timing: "exponential_inter_arrival"
      timing_params:
        lambda: 0.5  # 2 transactions per hour
      amount_decay: 0.02  # 2% reduction per hop (fees)
      network: "chain"
    indicators:
      - "Short holding periods"
      - "Transfers immediately following deposits"
      - "Decreasing amounts through chain"
    source: "FATF layering indicators"
```

### Smurfing (Distributed Deposits)
```yaml
- distributed_deposits:
    use_when: "Multiple depositors aggregating to single beneficiary"
    implementation:
      depositor_count: "poisson"
      depositor_params:
        lambda: 8
      per_depositor_amount: "truncated_lognormal"
      shared_attributes:
        address_probability: 0.4  # 40% share addresses
        phone_probability: 0.2    # 20% share phones
      network: "funnel"
    indicators:
      - "Multiple unrelated parties depositing to same account"
      - "Shared contact information among depositors"
      - "Geographic clustering of depositors"
    source: "FATF smurf indicators"
```

### Round-Tripping
```yaml
- round_tripping:
    use_when: "Funds returning to origin through intermediaries"
    implementation:
      cycle_length: "geometric"
      cycle_params:
        p: 0.4
        min: 3
        max: 6
      intermediate_jurisdictions: ["offshore", "secrecy"]
      amount_transformation: "slight_variation"  # ±5% per leg
      network: "round_trip"
    indicators:
      - "Funds return to originator or related party"
      - "Complex path through multiple jurisdictions"
      - "Apparent purpose for each leg obscures circular nature"
    source: "FATF trade-based ML indicators"
```

### Burst-and-Dormancy
```yaml
- burst_and_dormancy:
    use_when: "Account shows intense activity followed by dormancy"
    implementation:
      burst_duration_days: "geometric"
      burst_params:
        p: 0.2
        min: 3
      dormancy_duration_days: "geometric"
      dormancy_params:
        p: 0.05
        min: 30
      transactions_per_burst: "poisson"
      burst_txn_params:
        lambda: 15
    indicators:
      - "Intense activity for short period"
      - "Extended periods of no activity"
      - "Pattern repeats"
    source: "Domain heuristic"
```

---

## Network Topologies

### Funnel (Many-to-One)
```yaml
- funnel:
    use_when: "Multiple sources aggregating to single destination (smurfing)"
    parameters:
      - n_sources: {distribution: "poisson", lambda: 8}
      - n_sinks: {fixed: 1}
      - edge_type: "deposits_to"
    node_attributes:
      sources:
        role: "depositor"
        type: "person"
      sinks:
        role: "beneficiary"
        type: "account"
    example: "8 depositors → 1 foreign account"
    visualization: |
      A ──┐
      B ──┼──→ X
      C ──┤
      D ──┘
    source: "FATF funnel pattern"
```

### Hub-and-Spoke (Star)
```yaml
- hub_spoke:
    use_when: "Central coordinator with peripheral actors"
    parameters:
      - n_spokes: {distribution: "poisson", lambda: 6}
      - hub_role: "coordinator"
      - spoke_role: "operative"
      - edge_direction: "bidirectional"
    node_attributes:
      hub:
        role: "coordinator"
        type: "person"
        attributes: ["phone", "address"]
      spokes:
        role: "smurf"
        type: "person"
        shared_with_hub: ["phone"]  # Shared contact
    example: "Money mule recruiter with 6 mules"
    visualization: |
          B
          │
      A ──H── C
         /│\
        D E F
    source: "Domain heuristic - organized crime patterns"
```

### Chain (Layering)
```yaml
- chain:
    use_when: "Sequential transfers to obscure origin"
    parameters:
      - chain_length: {distribution: "geometric", p: 0.3, min: 3, max: 8}
      - amount_decay: {type: "float", default: 0.02, description: "Fee per hop"}
      - timing: {type: "string", default: "rapid", description: "Inter-hop timing"}
    node_attributes:
      first:
        role: "originator"
        type: "account"
      intermediate:
        role: "pass_through"
        type: "account"
        jurisdiction: "varies"
      last:
        role: "destination"
        type: "account"
    example: "A → B → C → D → E (5-hop layering)"
    visualization: |
      A → B → C → D → E
    source: "FATF layering indicators"
```

### Bipartite
```yaml
- bipartite:
    use_when: "Two distinct groups with transactions only between groups"
    parameters:
      - n_group_a: {distribution: "poisson", lambda: 5}
      - n_group_b: {distribution: "poisson", lambda: 3}
      - edge_density: {type: "float", default: 0.4, description: "Connection probability"}
      - edge_direction: "a_to_b"
    node_attributes:
      group_a:
        role: "depositor"
        type: "person"
        channel: "cash"
      group_b:
        role: "recipient"
        type: "account"
        channel: "wire"
    example: "Cash depositors ↔ Wire recipients"
    visualization: |
      Group A    Group B
        A1 ───┬──→ B1
        A2 ───┼──→ B2
        A3 ───┴──→ B3
    source: "Domain heuristic"
```

### Shell Cascade (Hierarchical)
```yaml
- shell_cascade:
    use_when: "Layered ownership through shell companies"
    parameters:
      - depth: {distribution: "geometric", p: 0.4, min: 2, max: 5}
      - branching_factor: {distribution: "poisson", lambda: 2}
      - relationship_type: "owns"
    node_attributes:
      root:
        role: "beneficial_owner"
        type: "person"
        hidden: true
      intermediate:
        role: "holding_company"
        type: "company"
        jurisdiction: "offshore"
      leaf:
        role: "operating_entity"
        type: "company"
        jurisdiction: "domestic"
    example: "Beneficial owner → Holding Co → Operating Co → Account"
    visualization: |
           BO (hidden)
          /  \
        H1    H2
       /  \    |
      O1  O2   O3
    source: "FATF shell company indicators"
```

### Round-Trip (Cyclic)
```yaml
- round_trip:
    use_when: "Funds returning to origin through intermediaries"
    parameters:
      - cycle_length: {type: "int", min: 3, max: 6}
      - intermediate_jurisdictions: {type: "list", default: ["offshore", "secrecy"]}
      - disguise_method: {type: "string", enum: ["trade", "loan", "investment"]}
    node_attributes:
      origin:
        role: "originator"
        type: "account"
      intermediates:
        role: "pass_through"
        type: "account"
        jurisdiction: "high_risk"
    example: "A → B → C → A (trade-based round-tripping)"
    visualization: |
      A → B → C
      ↑       ↓
      └───────┘
    source: "FATF TBML indicators"
```

### Fan-Out (One-to-Many)
```yaml
- fan_out:
    use_when: "Single source dispersing to many destinations"
    parameters:
      - n_sources: {fixed: 1}
      - n_destinations: {distribution: "poisson", lambda: 10}
      - amount_split: {type: "string", enum: ["equal", "random", "proportional"]}
    node_attributes:
      source:
        role: "distributor"
        type: "account"
      destinations:
        role: "recipient"
        type: "account"
        relationship_to_source: "unknown"
    example: "1 account → 10 unrelated recipients"
    visualization: |
           ┌──→ B1
           ├──→ B2
      A ───┼──→ B3
           ├──→ B4
           └──→ B5
    source: "Domain heuristic"
```

---

## Paper References

### AgentX (arXiv:2306.16424)
- **Focus**: Multi-agent transaction generation
- **Key techniques extracted**:
  - Pareto distribution for large transactions
  - Exponential inter-arrival times
  - Behavior profile sampling
  - Agent-based network construction
- **Applicable to**: Amount distributions, timing patterns

### AML-Sim
- **Focus**: AML simulation with network topology
- **Key techniques extracted**:
  - Negative binomial for overdispersed counts
  - Network topology generation
  - Alert pattern injection
  - Temporal pattern modeling
- **Applicable to**: Count distributions, network topologies

### FATF Guidance Documents
- **Focus**: Real-world money laundering typologies
- **Key techniques extracted**:
  - Structuring thresholds by jurisdiction
  - Temporal clustering indicators
  - Network relationship patterns
  - Jurisdiction risk categorization
- **Applicable to**: Sampling patterns, network topologies

---

## Change Log

Track technique evolution as new patterns are added.

| Date | Change Type | Element | Description | Triggered By |
|------|-------------|---------|-------------|--------------|
| 2026-02-19 | Initial | All | Initial techniques with distributions, patterns, topologies | System design |

### Pending Techniques

Track proposed techniques awaiting implementation:

| Proposed | Category | Description | Status |
|----------|----------|-------------|--------|
| - | - | - | - |

---

## References

- [[red_flag_seeder_agent|Seeder Agent Design]] - Agent that uses these techniques
- [[red_flag_data_model|Data Model]] - Primitives that techniques operate on
- [[red_flag_specifier_agent|Specifier Agent]] - Upstream agent producing contract schemas
- [[LLM-Based AML Transaction Simulation - Research Notes|Research Notes]] - Overall system architecture
