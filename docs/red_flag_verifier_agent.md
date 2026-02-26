# Red Flag Verifier Agent

**Related:** [[red_flag_seeder_agent|Seeder Agent]] | [[red_flag_simulator_agent|Simulator Agent]] | [[simulation_ontology|Simulation Ontology]] | [[agentic_system_design|System Design]]

---

## Overview

The **Verifier Agent** is the fourth stage of the agentic pipeline. It validates that generated transactions satisfy the red flag constraints and provides feedback to the Seeder for iterative refinement.

```
Transactions → VERIFIER AGENT → Validation Report → (Seeder Agent feedback)
                 (constraint checker)      (pass/fail + metrics)
```

> [!note] Closed-Loop Architecture
> The Verifier enables a feedback loop: when constraints are violated, the Seeder receives detailed feedback to adjust distributions and regenerate. This addresses LLM numerical reasoning limitations by validating empirically on actual outputs.

### Key Design Decisions

| Decision | Rationale |
|----------|-----------|
| **Quantify red flags** | Translates natural language constraints into executable assertions |
| **Calculate from transactions** | Measures actual values from generated data |
| **Feedback to Seeder** | Provides actionable adjustment hints, not just pass/fail |
| **Iteration memory** | Seeder receives previous contract to avoid repeated failures |
| **Convergence limits** | Maximum iterations prevent infinite loops |
| **Deterministic core** | Numerical calculations are precise, not LLM-estimated |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                    RED FLAG VERIFIER AGENT                           │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  INPUTS:                                                             │
│    • Contract Schema (from Specifier) - original constraints        │
│    • Seeded Contract (from Seeder) - distributions used             │
│    • Transactions (from Simulator) - generated data                 │
│                                                                      │
│         ┌────────────────────────────────────────────┐              │
│         │        VERIFIER AGENT                       │              │
│         │  ┌──────────────────────────────────────┐  │              │
│         │  │ 1. Parse red flag into assertions    │  │              │
│         │  │ 2. Calculate metrics from txns       │  │              │
│         │  │ 3. Compare against thresholds        │  │              │
│         │  │ 4. Generate feedback if failed       │  │              │
│         │  └──────────────────────────────────────┘  │              │
│         └────────────────────────────────────────────┘              │
│                           │                                          │
│                    ┌──────▼──────┐                                  │
│                    │ VALIDATION  │                                  │
│                    │   REPORT    │                                  │
│                    └─────────────┘                                  │
│                                                                      │
│  OUTPUT: {passed, assertions, metrics, feedback}                    │
│          If failed → feedback sent to Seeder                        │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Agent Workflow

```
┌─────────────────────────────────────────────────────────────────────┐
│  VERIFIER AGENT WORKFLOW                                             │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  INPUT: Contract Schema + Seeded Contract + Transactions            │
│                                                                      │
│  1. PARSE RED FLAG INTO ASSERTIONS                                   │
│     Translate natural language constraints into quantifiable checks │
│     └─→ "under $10K" → assertion: max(amount) < 10000               │
│     └─→ "multiple deposits" → assertion: count >= threshold         │
│     └─→ "within 5 days" → assertion: max(date) - min(date) <= 5     │
│     └─→ "funnel to single" → assertion: unique(sink_accounts) == 1  │
│                                                                      │
│  2. DEFINE METRICS                                                   │
│     Specify how to calculate each metric from transaction data      │
│     └─→ max_amount: max(txn.amount for all txns)                    │
│     └─→ count_in_window: count(txns within time window)             │
│     └─→ topology_type: infer_topology(transaction_graph)            │
│                                                                      │
│  3. CALCULATE METRICS                                                │
│     Execute calculations on generated transactions                  │
│     └─→ Deterministic calculations (not LLM-estimated)              │
│     └─→ Statistical aggregations (percentiles, means, etc.)         │
│     └─→ Graph analysis (for network patterns)                       │
│                                                                      │
│  4. EVALUATE ASSERTIONS                                              │
│     Compare calculated metrics against thresholds                   │
│     └─→ For each assertion: actual vs expected                      │
│     └─→ Record pass/fail + magnitude of violation                   │
│                                                                      │
│  5. GENERATE FEEDBACK (if any failures)                              │
│     Create actionable adjustment hints for Seeder                   │
│     └─→ Which parameters need adjustment                            │
│     └─→ Direction of adjustment (increase/decrease)                 │
│     └─→ Suggested magnitude based on violation gap                  │
│                                                                      │
│  6. EMIT VALIDATION REPORT                                           │
│     Output complete validation results                              │
│     └─→ Overall pass/fail                                           │
│     └─→ Per-assertion results                                       │
│     └─→ Feedback for Seeder (if failed)                             │
│     └─→ Iteration count                                             │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Assertion Types

The Verifier translates red flag constraints into executable assertions organized by category:

### Amount Assertions

| Assertion | Description | Calculation | Example Red Flag Trigger |
|-----------|-------------|-------------|--------------------------|
| `max_amount` | Maximum transaction amount | `max(txn.amount)` | "under $10,000" |
| `min_amount` | Minimum transaction amount | `min(txn.amount)` | "at least $5,000" |
| `amount_percentile` | Nth percentile of amounts | `percentile(amounts, N)` | "most amounts near threshold" |
| `total_amount` | Sum of all amounts | `sum(txn.amount)` | "totaling over $50,000" |
| `amount_variance` | Spread of amounts | `var(txn.amount)` | "consistent amounts" |

### Count Assertions

| Assertion | Description | Calculation | Example Red Flag Trigger |
|-----------|-------------|-------------|--------------------------|
| `transaction_count` | Total number of transactions | `len(transactions)` | "multiple transactions" |
| `count_in_window` | Transactions within time period | `count(txns in window)` | "within 5 days" |
| `count_per_entity` | Transactions per actor | `count(txns grouped by entity)` | "each depositor makes 3-5" |
| `unique_entities` | Distinct actors involved | `count(distinct entity_id)` | "multiple persons" |

### Temporal Assertions

| Assertion | Description | Calculation | Example Red Flag Trigger |
|-----------|-------------|-------------|--------------------------|
| `window_span` | Time span of activity | `max(date) - min(date)` | "within 5 days" |
| `inter_arrival_mean` | Average time between txns | `mean(time_deltas)` | "rapid succession" |
| `burst_detected` | Activity clustering | `detect_bursts(timestamps)` | "burst of activity" |
| `business_hours_pct` | Percentage during business hours | `pct(txns in 9am-5pm)` | "outside business hours" |

### Network Assertions

| Assertion | Description | Calculation | Example Red Flag Trigger |
|-----------|-------------|-------------|--------------------------|
| `topology_type` | Network structure pattern | `infer_topology(graph)` | "funnel pattern" |
| `sink_count` | Number of final destinations | `count(nodes with out_degree=0)` | "single beneficiary" |
| `source_count` | Number of originators | `count(nodes with in_degree=0)` | "multiple depositors" |
| `shared_attribute_groups` | Entities sharing attributes | `group_by(attribute).count()` | "sharing addresses" |
| `max_path_length` | Longest chain in network | `max_path(graph)` | "through multiple accounts" |

### Baseline Deviation Assertions

| Assertion | Description | Calculation | Example Red Flag Trigger |
|-----------|-------------|-------------|--------------------------|
| `deviation_ratio` | Actual vs expected ratio | `actual / expected` | "inconsistent with occupation" |
| `peer_percentile` | Position relative to peers | `percentile_rank(entity, peers)` | "outlier compared to similar" |
| `baseline_variance_ratio` | Change in variability | `var(post) / var(pre)` | "sudden change in pattern" |

---

## Red Flag → Assertions: Examples

### Example 1: Structuring (Type 1A)

**Red Flag:** "Multiple cash deposits under $10,000 within a 5-day period"

```yaml
assertions:
  - name: "max_amount"
    operator: "<"
    threshold: 10000
    tolerance: 0          # Hard constraint

  - name: "min_amount"
    operator: ">"
    threshold: 8000
    tolerance: 500        # Soft - clustering near threshold
    description: "Structuring typically clusters in 80-99% of threshold"

  - name: "transaction_count"
    operator: ">="
    threshold: 3
    tolerance: 0
    description: "'Multiple' means at least 3"

  - name: "window_span"
    operator: "<="
    threshold: 5
    unit: "days"
    tolerance: 0

  - name: "channel"
    operator: "=="
    value: "cash"
    check_type: "all"     # All transactions must be cash
```

### Example 2: Network Pattern (Type 3B)

**Red Flag:** "Persons sharing addresses making cash deposits that funnel to single foreign beneficiary"

```yaml
assertions:
  - name: "topology_type"
    operator: "=="
    value: "funnel"

  - name: "sink_count"
    operator: "=="
    threshold: 1
    description: "'Single beneficiary' means exactly 1 sink"

  - name: "source_count"
    operator: ">="
    threshold: 3
    description: "'Persons' (plural) sharing addresses"

  - name: "shared_attribute_groups"
    attribute: "address"
    operator: ">="
    threshold: 1
    min_group_size: 2
    description: "At least one address shared by 2+ persons"

  - name: "channel"
    operator: "=="
    value: "cash"
    check_type: "source_transactions"

  - name: "beneficiary_jurisdiction"
    operator: "in"
    values: ["high_risk_jurisdictions"]
    description: "'Foreign' interpreted as high-risk"
```

### Example 3: Baseline Deviation (Type 2A)

**Red Flag:** "Transaction volume inconsistent with stated occupation"

```yaml
assertions:
  - name: "deviation_ratio"
    operator: ">"
    threshold: 3.0
    description: "Actual volume > 3x expected for occupation"
    calculation:
      actual: "sum(txn.amount for year)"
      expected: "persona.expected_annual_income"

  - name: "persona_defined"
    operator: "exists"
    fields: ["occupation", "expected_income"]
    description: "Baseline must be established for deviation"
```

---

## Metric Calculation Library

The Verifier uses a library of deterministic calculation functions:

### Amount Metrics

```python
def calculate_amount_metrics(transactions: list[Transaction]) -> dict:
    amounts = [t.amount for t in transactions]
    return {
        "max_amount": max(amounts),
        "min_amount": min(amounts),
        "mean_amount": statistics.mean(amounts),
        "median_amount": statistics.median(amounts),
        "total_amount": sum(amounts),
        "amount_stddev": statistics.stdev(amounts) if len(amounts) > 1 else 0,
        "amount_p90": percentile(amounts, 90),
        "amount_p10": percentile(amounts, 10),
    }
```

### Count Metrics

```python
def calculate_count_metrics(
    transactions: list[Transaction],
    window_days: int = None
) -> dict:
    metrics = {
        "transaction_count": len(transactions),
        "unique_source_entities": len(set(t.source_entity for t in transactions)),
        "unique_sink_accounts": len(set(t.destination_account for t in transactions)),
    }

    if window_days:
        metrics["max_count_in_window"] = max_rolling_count(
            transactions,
            window_days=window_days
        )

    return metrics
```

### Network Metrics

```python
def calculate_network_metrics(transactions: list[Transaction]) -> dict:
    graph = build_transaction_graph(transactions)

    return {
        "topology_type": infer_topology(graph),  # funnel, chain, hub_spoke, etc.
        "source_count": count_sources(graph),     # nodes with in_degree=0
        "sink_count": count_sinks(graph),         # nodes with out_degree=0
        "max_path_length": longest_path(graph),
        "cycle_detected": has_cycles(graph),
        "connected_components": count_components(graph),
    }

def infer_topology(graph: nx.DiGraph) -> str:
    """Infer network topology from transaction graph."""
    sources = [n for n in graph.nodes if graph.in_degree(n) == 0]
    sinks = [n for n in graph.nodes if graph.out_degree(n) == 0]

    if len(sinks) == 1 and len(sources) > 2:
        return "funnel"
    elif len(sources) == 1 and len(sinks) > 2:
        return "fan_out"
    elif is_linear_chain(graph):
        return "chain"
    elif has_central_hub(graph):
        return "hub_spoke"
    elif has_cycles(graph):
        return "circular"
    else:
        return "mesh"
```

### Shared Attribute Metrics

```python
def calculate_shared_attributes(
    entities: list[Entity],
    attribute: str
) -> dict:
    groups = defaultdict(list)
    for entity in entities:
        attr_value = getattr(entity, attribute)
        groups[attr_value].append(entity.id)

    # Filter to groups with 2+ members
    shared_groups = {k: v for k, v in groups.items() if len(v) >= 2}

    return {
        "shared_attribute_groups": len(shared_groups),
        "max_group_size": max(len(g) for g in shared_groups.values()) if shared_groups else 0,
        "entities_in_shared_groups": sum(len(g) for g in shared_groups.values()),
    }
```

---

## Validation Report Format

### Structure

```yaml
validation_report:
  # ─────────────────────────────────────────────────────────
  # METADATA
  # ─────────────────────────────────────────────────────────
  red_flag: string              # Original red flag text
  iteration: int                # Current iteration (1-indexed)
  max_iterations: int           # Configured maximum
  timestamp: datetime

  # ─────────────────────────────────────────────────────────
  # OVERALL RESULT
  # ─────────────────────────────────────────────────────────
  passed: bool                  # All assertions satisfied
  assertions_passed: int
  assertions_failed: int
  assertions_total: int

  # ─────────────────────────────────────────────────────────
  # PER-ASSERTION RESULTS
  # ─────────────────────────────────────────────────────────
  assertions:
    - name: string
      passed: bool
      expected: string          # Human-readable expectation
      actual: any               # Calculated value
      gap: any                  # Difference (if failed)
      severity: string          # critical, warning, info

  # ─────────────────────────────────────────────────────────
  # FEEDBACK FOR SEEDER (only if failed)
  # ─────────────────────────────────────────────────────────
  feedback:
    violations:
      - assertion: string
        parameter: string       # Seeded contract parameter to adjust
        direction: string       # increase, decrease, tighten, widen
        magnitude: string       # suggested adjustment magnitude
        rationale: string

    previous_contract_id: string  # Reference to last seeded contract

  # ─────────────────────────────────────────────────────────
  # SPECIAL STATUSES
  # ─────────────────────────────────────────────────────────
  status: string                # passed, failed, unsatisfiable, max_iterations
  unsatisfiable_reason: string  # If constraints are mathematically impossible
```

### Example: Failed Validation

```yaml
validation_report:
  red_flag: "Multiple cash deposits under $10K within 5 days"
  iteration: 2
  max_iterations: 5
  timestamp: "2026-02-22T10:30:00Z"

  passed: false
  assertions_passed: 3
  assertions_failed: 2
  assertions_total: 5

  assertions:
    - name: "max_amount"
      passed: true
      expected: "< 10000"
      actual: 9847

    - name: "min_amount"
      passed: false
      expected: "> 8000"
      actual: 6200
      gap: -1800
      severity: "warning"

    - name: "transaction_count"
      passed: true
      expected: ">= 6"
      actual: 8

    - name: "count_in_window"
      passed: false
      expected: ">= 6 in 5 days"
      actual: 4
      gap: -2
      severity: "critical"

    - name: "channel"
      passed: true
      expected: "all == cash"
      actual: "all cash"

  feedback:
    violations:
      - assertion: "min_amount"
        parameter: "transaction.amount.sigma"
        direction: "decrease"
        magnitude: "reduce by ~30% (0.15 → 0.10)"
        rationale: "Amount distribution too spread; tighten to cluster near threshold"

      - assertion: "count_in_window"
        parameter: "transaction.timestamps.cluster_factor"
        direction: "increase"
        magnitude: "increase by ~40% (0.35 → 0.50)"
        rationale: "Transactions too spread across window; increase temporal clustering"

    previous_contract_id: "seed_v2_abc123"

  status: "failed"
```

### Example: Unsatisfiable Constraints

```yaml
validation_report:
  red_flag: "100 transactions under $10K totaling $2M"
  iteration: 1

  passed: false

  status: "unsatisfiable"
  unsatisfiable_reason: |
    Constraint conflict detected:
    - max_amount < $10,000
    - transaction_count = 100
    - total_amount >= $2,000,000

    Mathematical impossibility: 100 × $9,999 = $999,900 < $2,000,000

    Suggested resolution:
    - Increase transaction_count to >= 201
    - OR relax total_amount constraint
    - OR relax max_amount constraint
```

---

## Feedback Generation Logic

### Direction Determination

| Violation Type | Direction | Rationale |
|----------------|-----------|-----------|
| `actual > threshold` | decrease | Value too high |
| `actual < threshold` | increase | Value too low |
| `variance too high` | tighten | Distribution too spread |
| `variance too low` | widen | Distribution too concentrated |
| `wrong topology` | restructure | Network pattern incorrect |

### Magnitude Estimation

```python
def estimate_adjustment_magnitude(
    expected: float,
    actual: float,
    param_type: str
) -> str:
    """Estimate how much to adjust a distribution parameter."""

    gap_ratio = abs(expected - actual) / expected

    if param_type == "mu":
        # For location parameters, adjust proportionally
        if gap_ratio < 0.1:
            return "minor adjustment (~5%)"
        elif gap_ratio < 0.3:
            return "moderate adjustment (~15-20%)"
        else:
            return "significant adjustment (~30%+)"

    elif param_type == "sigma":
        # For scale parameters, inverse relationship
        if actual > expected:  # Too spread
            return f"reduce by ~{int(gap_ratio * 100)}%"
        else:  # Too concentrated
            return f"increase by ~{int(gap_ratio * 100)}%"

    elif param_type == "lambda":
        # For rate parameters
        return f"adjust from {actual:.2f} toward {expected:.2f}"
```

### Parameter Mapping

The Verifier maps assertion failures to seeded contract parameters:

| Assertion | Seeded Contract Parameter | Adjustment Type |
|-----------|---------------------------|-----------------|
| `max_amount` | `transaction.amount.upper` | bound |
| `min_amount` | `transaction.amount.lower` or `mu` | bound or location |
| `amount_percentile` | `transaction.amount.sigma` | scale |
| `transaction_count` | `transaction.count.lambda` | rate |
| `count_in_window` | `transaction.timestamps.cluster_factor` | clustering |
| `topology_type` | `network.topology` | structural |
| `source_count` | `network.n_sources` | count |

---

## Iteration Protocol

### Flow with Feedback Loop

```
┌─────────────────────────────────────────────────────────────────────┐
│  ITERATION PROTOCOL                                                  │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  Iteration 1:                                                        │
│    Seeder → Seeded Contract v1                                      │
│    Simulator → Transactions v1                                      │
│    Verifier → Validation Report                                     │
│      └─→ FAIL: 2 violations                                         │
│      └─→ Feedback: {adjust sigma, adjust cluster_factor}            │
│                                                                      │
│  Iteration 2:                                                        │
│    Seeder receives:                                                  │
│      • Original contract schema                                     │
│      • Previous seeded contract (v1)                                │
│      • Validation feedback                                          │
│    Seeder → Seeded Contract v2 (adjusted)                           │
│    Simulator → Transactions v2 (full regeneration)                  │
│    Verifier → Validation Report                                     │
│      └─→ FAIL: 1 violation (improved)                               │
│                                                                      │
│  Iteration 3:                                                        │
│    Seeder → Seeded Contract v3                                      │
│    Simulator → Transactions v3                                      │
│    Verifier → Validation Report                                     │
│      └─→ PASS: all assertions satisfied                             │
│      └─→ Return final transactions                                  │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

### Convergence Rules

| Condition | Action |
|-----------|--------|
| All assertions pass | Return transactions, success |
| Max iterations reached | Return best attempt + warning |
| Constraints unsatisfiable | Return error + explanation |
| No improvement in 2 iterations | Escalate to user |
| Same violation pattern repeats | Try alternative technique |

### Seeder Memory Across Iterations

```yaml
seeder_iteration_context:
  iteration: 3

  history:
    - iteration: 1
      contract_id: "seed_v1_xyz"
      violations: ["min_amount", "count_in_window"]
      adjustments_made: null  # First attempt

    - iteration: 2
      contract_id: "seed_v2_abc"
      violations: ["count_in_window"]
      adjustments_made:
        - parameter: "transaction.amount.sigma"
          from: 0.15
          to: 0.10
          result: "min_amount now passes"

  current_attempt:
    contract_id: "seed_v3_def"
    remaining_violations: []
    adjustments_made:
      - parameter: "transaction.timestamps.cluster_factor"
        from: 0.35
        to: 0.55
```

---

## Implementation

### Verifier Agent Structure

```python
class VerifierAgent:
    """
    Validates generated transactions against red flag constraints.
    Provides feedback to Seeder for iterative refinement.
    """

    def __init__(self, max_iterations: int = 5):
        self.max_iterations = max_iterations
        self.metric_calculator = MetricCalculator()

    def verify(
        self,
        contract_schema: dict,
        seeded_contract: dict,
        transactions: list[Transaction],
        iteration: int = 1
    ) -> ValidationReport:
        """Main verification entry point."""

        # Step 1: Parse red flag into assertions
        assertions = self.parse_assertions(contract_schema)

        # Step 2: Calculate metrics from transactions
        metrics = self.calculate_metrics(transactions, assertions)

        # Step 3: Evaluate assertions
        results = self.evaluate_assertions(assertions, metrics)

        # Step 4: Generate feedback if failed
        feedback = None
        if not all(r.passed for r in results):
            feedback = self.generate_feedback(
                results,
                seeded_contract
            )

        # Step 5: Build and return report
        return self.build_report(
            contract_schema=contract_schema,
            results=results,
            feedback=feedback,
            iteration=iteration
        )
```

### Tool Signatures

```python
@tool
def parse_red_flag_assertions(
    red_flag: str,
    contract_schema: dict
) -> list[dict]:
    """
    Translate red flag into quantifiable assertions.

    Returns: [
        {
            name: str,
            operator: str,
            threshold: any,
            tolerance: float,
            calculation: str
        }
    ]
    """
    ...

@tool
def calculate_metrics(
    transactions: list[dict],
    assertions: list[dict]
) -> dict:
    """
    Calculate all required metrics from transaction data.
    Uses deterministic calculations, not LLM estimation.

    Returns: {metric_name: calculated_value, ...}
    """
    ...

@tool
def evaluate_assertions(
    assertions: list[dict],
    metrics: dict
) -> list[dict]:
    """
    Compare calculated metrics against assertion thresholds.

    Returns: [
        {
            name: str,
            passed: bool,
            expected: str,
            actual: any,
            gap: any,
            severity: str
        }
    ]
    """
    ...

@tool
def generate_feedback(
    failed_assertions: list[dict],
    seeded_contract: dict,
    iteration_history: list[dict]
) -> dict:
    """
    Generate actionable feedback for Seeder.

    Returns: {
        violations: [{assertion, parameter, direction, magnitude, rationale}],
        previous_contract_id: str
    }
    """
    ...

@tool
def detect_unsatisfiable(
    assertions: list[dict]
) -> dict:
    """
    Check if assertion combination is mathematically satisfiable.

    Returns: {
        satisfiable: bool,
        conflicts: [{assertions: [], reason: str}],
        suggested_relaxations: [str]
    }
    """
    ...
```

### MCP Tool Schemas

```yaml
tools:
  - name: "parse_assertions"
    description: "Translate red flag into quantifiable assertions"
    parameters:
      red_flag:
        type: string
      contract_schema:
        type: object
    returns:
      assertions:
        type: array

  - name: "calculate_metrics"
    description: "Calculate metrics from generated transactions"
    parameters:
      transactions:
        type: array
      required_metrics:
        type: array
    returns:
      metrics:
        type: object

  - name: "evaluate_assertions"
    description: "Compare metrics against thresholds"
    parameters:
      assertions:
        type: array
      metrics:
        type: object
    returns:
      results:
        type: array

  - name: "generate_feedback"
    description: "Create adjustment hints for Seeder"
    parameters:
      failed_assertions:
        type: array
      seeded_contract:
        type: object
    returns:
      feedback:
        type: object

  - name: "check_satisfiability"
    description: "Verify constraints are mathematically compatible"
    parameters:
      assertions:
        type: array
    returns:
      satisfiable:
        type: boolean
      conflicts:
        type: array
```

---

## LLM vs Deterministic Split

The Verifier uses a hybrid approach:

| Task | Approach | Rationale |
|------|----------|-----------|
| Parse red flag → assertions | **LLM** | Natural language understanding |
| Calculate metrics | **Deterministic** | Precise numerical calculations |
| Evaluate pass/fail | **Deterministic** | Exact comparison |
| Map violations → parameters | **LLM** | Semantic understanding of relationships |
| Estimate adjustment magnitude | **Hybrid** | Formula + domain knowledge |
| Detect unsatisfiability | **Deterministic** | Mathematical constraint checking |
| Explain failures | **LLM** | Natural language generation |

---

## Edge Cases

### Soft vs Hard Constraints

```yaml
# Hard constraint - must be satisfied exactly
- name: "max_amount"
  operator: "<"
  threshold: 10000
  tolerance: 0
  severity: "critical"

# Soft constraint - approximate satisfaction acceptable
- name: "min_amount"
  operator: ">"
  threshold: 8000
  tolerance: 500         # 7500 is acceptable
  severity: "warning"
```

### Statistical Assertions

For probabilistic constraints ("most", "typically", "usually"):

```yaml
- name: "amount_clustering"
  type: "percentile"
  assertion: "p90_amount > 0.8 * threshold"
  description: "90% of amounts should be above 80% of threshold"
  tolerance: 0.05        # 85% instead of 90% is acceptable
```

### Network Topology Verification

```yaml
- name: "topology_match"
  type: "structural"
  expected: "funnel"
  verification:
    - single_sink: true
    - multiple_sources: ">= 3"
    - no_cycles: true
    - all_paths_to_sink: true
```

---

## References

- [[red_flag_seeder_agent|Seeder Agent]] - Receives feedback from Verifier
- [[simulation_ontology|Simulation Ontology]] - Transaction structure for metric calculation
- [[agentic_system_design|System Design]] - Overall pipeline architecture
- [[red_flag_specifier_agent|Specifier Agent]] - Provides original contract schema
