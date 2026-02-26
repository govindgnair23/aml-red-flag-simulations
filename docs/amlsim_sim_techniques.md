# AMLSim Unique Simulation Techniques

This document outlines simulation techniques from the `amlsim` (Java) framework that are **NOT already present** in amlgentex. These techniques can be exposed as Python functions/tools for a coding agent.

---

## Scheduling & Timing Tools

### 1. Multi-Mode Transaction Scheduling

Four distinct scheduling modes for transaction timing within patterns.

```python
class SchedulingMode(Enum):
    FIXED_INTERVAL = 0    # Equal spacing, supports batching
    RANDOM_INTERVAL = 1   # Sequential order, random spacing
    UNORDERED = 2         # Completely random timing
    SIMULTANEOUS = 3      # All transactions at single step

def schedule_transactions_multimode(
    n_transactions: int,
    start_step: int,
    end_step: int,
    mode: SchedulingMode,
    seed: int = None
) -> list[int]:
    """
    Schedule transaction steps using one of four modes.

    FIXED_INTERVAL: steps[i] = start + i * (duration / n_transactions)
    RANDOM_INTERVAL: Sequential order with random spacing
    UNORDERED: Random steps without ordering constraints
    SIMULTANEOUS: All at single randomly selected step
    """
```

| Mode | Behavior | Use Case |
|------|----------|----------|
| FIXED_INTERVAL | Evenly spaced, sequential | Regular payment schedules |
| RANDOM_INTERVAL | Sequential but variable timing | Natural transaction flow |
| UNORDERED | No ordering constraints | Chaotic activity patterns |
| SIMULTANEOUS | All at once | Coordinated fraud attacks |

---

### 2. Step-Bounded Alert Windows

Constrain SAR patterns to specific time windows.

```python
def create_alert_window(
    start_step: int,
    end_step: int,
    pattern_id: int
) -> dict:
    """
    Define temporal bounds for suspicious activity.
    All SAR transactions must occur within [start_step, end_step].

    Enables modeling of:
    - Seasonal fraud patterns
    - Time-limited money laundering operations
    - Multiple disjoint alert periods
    """

def is_valid_step(step: int, alert_window: dict) -> bool:
    """Check if step falls within alert window bounds."""
```

---

### 3. Decentralized Start Step Initialization

Distribute pattern start times to avoid artificial clustering.

```python
def generate_decentralized_start_steps(
    n_patterns: int,
    total_steps: int,
    distribution: str = "uniform",
    seed: int = None
) -> list[int]:
    """
    Generate randomized start steps for patterns.
    Prevents unrealistic clustering at step 0.

    distribution: "uniform" | "normal" | "exponential"
    """
```

---

## Amount Generation Tools

### 4. Targeted Transaction Amount

Balance-aware amount generation with intelligent clamping.

```python
def generate_targeted_amount(
    target_amount: float,
    min_amount: float,
    max_amount: float,
    seed: int = None
) -> float:
    """
    Generate transaction amount based on target (typically sender balance).

    Algorithm:
    1. Clamp target to [min_amount, max_amount]
    2. If (target - min_amount) <= 100: return target exactly
    3. Otherwise: random sample from [adjusted_min, adjusted_max]

    Preserves specific amount patterns while respecting constraints.
    """
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `target_amount` | float | Desired amount (often sender's balance) |
| `min_amount` | float | Minimum allowed transaction |
| `max_amount` | float | Maximum allowed transaction |

---

### 5. Progressive Margin Deduction

Apply money laundering fees at each transaction hop.

```python
def apply_margin_deduction(
    amount: float,
    margin_ratio: float,
    n_hops: int = 1
) -> tuple[float, float]:
    """
    Deduct margin (fee) from amount for each hop.

    margin = amount * margin_ratio
    net_amount = amount - margin

    Returns: (net_amount, total_margin_collected)

    For multi-hop: applies progressively
    final = amount * (1 - margin_ratio)^n_hops
    """

def calculate_cycle_amounts(
    initial_amount: float,
    n_members: int,
    margin_ratio: float
) -> list[float]:
    """
    Calculate progressive amounts for cycle pattern.
    Each hop reduces amount by margin_ratio.

    Returns list of amounts for each transaction in cycle.
    """
```

---

## Pattern Tools

### 6. Random Walk Pattern

Dynamic chain-based transactions following graph edges.

```python
def create_random_walk_pattern(
    start_account: int,
    graph_edges: dict[int, list[int]],
    n_steps: int,
    amount_generator: callable,
    duration_params: dict,
    seed: int = None
) -> list[dict]:
    """
    Create chain pattern following random graph traversal.

    Algorithm:
    1. Start at start_account
    2. Select random outgoing edge to next account
    3. Next account becomes new sender
    4. Repeat for n_steps

    Amount based on current sender's balance (dynamic).
    Creates unpredictable but connected transaction chains.
    """
```

---

### 7. Stack Typology (3-Tier Layered)

Fixed 3-layer hierarchy with full bipartite connections.

```python
def create_stack_pattern(
    members: list[int],
    total_amount: float,
    duration_params: dict,
    margin_ratio: float = 0.1,
    scheduling_mode: SchedulingMode = SchedulingMode.RANDOM_INTERVAL,
    seed: int = None
) -> list[dict]:
    """
    Create 3-tier layered transaction pattern.

    Tier allocation:
    - Originators: members[0 : n//3]
    - Intermediaries: members[n//3 : 2n//3]
    - Beneficiaries: members[2n//3 : n]

    Connections:
    - Each originator → ALL intermediaries
    - ALL intermediaries → each beneficiary

    Models layering stage with predictable routing.
    """
```

---

### 8. Bipartite Homogeneous Pattern

Strict two-tier partitioning with uniform distribution.

```python
def create_bipartite_homogeneous(
    members: list[int],
    total_amount: float,
    duration_params: dict,
    scheduling_mode: SchedulingMode = SchedulingMode.RANDOM_INTERVAL,
    seed: int = None
) -> list[dict]:
    """
    Create strict 50-50 bipartite pattern.

    - First half: exclusive originators
    - Second half: exclusive beneficiaries
    - Each originator sends to ALL beneficiaries
    - All originators send same amount (homogeneous)

    Complete bipartite graph between halves.
    """
```

---

### 9. Stateful Forward Chain Pattern

Sequential beneficiary cycling with persistent state.

```python
class StatefulForwardPattern:
    """
    Forward pattern that maintains state across simulation steps.
    Each transaction advances to next beneficiary in rotation.
    """

    def __init__(
        self,
        sender: int,
        beneficiaries: list[int],
        amount_params: dict
    ):
        self.sender = sender
        self.beneficiaries = beneficiaries
        self.current_index = 0

    def get_next_transaction(self, step: int) -> dict:
        """
        Get next transaction in rotation.
        Index persists across calls.
        """
        beneficiary = self.beneficiaries[self.current_index]
        self.current_index = (self.current_index + 1) % len(self.beneficiaries)
        return {"sender": self.sender, "receiver": beneficiary, "step": step}
```

---

### 10. Mutual Pattern with Counter-Party History

Bidirectional transactions with relationship memory.

```python
class MutualPatternWithHistory:
    """
    Mutual pattern that tracks previous transaction partners.
    Accounts preferentially transact with past counter-parties.
    """

    def __init__(self, accounts: list[int]):
        self.accounts = accounts
        self.history: dict[int, list[int]] = {a: [] for a in accounts}

    def add_transaction(self, sender: int, receiver: int):
        """Record transaction and update history."""
        self.history[receiver].append(sender)

    def get_preferred_receiver(self, sender: int, seed: int = None) -> int:
        """
        Get receiver, preferring past senders to this account.
        Models real liquidity/counter-party relationships.
        """
```

---

### 11. Periodical Pattern with Adaptive Batching

Interval-based transactions with destination grouping.

```python
def create_periodical_with_batching(
    sender: int,
    receivers: list[int],
    amount_params: dict,
    interval_steps: int,
    total_steps: int,
    seed: int = None
) -> list[dict]:
    """
    Create periodic transactions with adaptive batching.

    If many receivers relative to transaction count:
    - Groups multiple receivers per step
    - Batch size = ceil(n_receivers / n_transactions)

    Index-based cycling through destinations.
    """
```

---

## Account & Entity Tools

### 12. Branch System with Cash Transactions

Multi-branch banking with cash deposit/withdrawal modeling.

```python
@dataclass
class Branch:
    branch_id: int
    accounts: list[int]

def assign_accounts_to_branches(
    accounts: list[int],
    n_branches: int
) -> list[Branch]:
    """
    Distribute accounts across branches (cyclic assignment).
    account_i → branch[i % n_branches]
    """

def create_cash_in_model(
    account: int,
    branch: Branch,
    interval: int,
    min_amount: float,
    max_amount: float,
    is_sar: bool = False
) -> dict:
    """
    Model for cash deposits at branch.
    Different parameters for SAR vs normal accounts.
    """

def create_cash_out_model(
    account: int,
    branch: Branch,
    interval: int,
    min_amount: float,
    max_amount: float,
    is_sar: bool = False
) -> dict:
    """
    Model for cash withdrawals at branch.
    Tracks branch-specific withdrawal patterns.
    """
```

| Parameter | Normal Account | SAR Account |
|-----------|---------------|-------------|
| `interval` | Longer (monthly) | Shorter (weekly) |
| `min_amount` | Lower | Higher |
| `max_amount` | Standard | Near CTR threshold |

---

### 13. SAR Account with Alert Cycling

Account that rotates through multiple assigned alerts.

```python
class SARAccountWithAlertCycling:
    """
    SAR account assigned to multiple alert patterns.
    Cycles through alerts via modulo when generating transactions.
    """

    def __init__(self, account_id: int, alerts: list[int]):
        self.account_id = account_id
        self.alerts = alerts
        self.counter = 0

    def get_current_alert(self) -> int:
        """Get current alert using cycling counter."""
        alert = self.alerts[self.counter % len(self.alerts)]
        self.counter += 1
        return alert
```

---

### 14. Account Group Multiplicity

Allow accounts to belong to multiple pattern groups simultaneously.

```python
@dataclass
class AccountGroup:
    group_id: int
    group_type: str  # "normal" | "alert"
    members: list[int]

def assign_account_to_groups(
    account_id: int,
    group_ids: list[int],
    groups: dict[int, AccountGroup]
) -> None:
    """
    Assign account to multiple groups.
    Enables complex overlapping behavior:
    - Same account in 3 normal pattern groups
    - Same account in 2 alert groups
    """

def get_account_groups(
    account_id: int,
    groups: dict[int, AccountGroup]
) -> list[AccountGroup]:
    """Get all groups an account belongs to."""
```

---

## Configuration & Parameters

### 15. Multi-Dimensional Parameter Matrix

Fine-grained control based on account type combinations.

```python
@dataclass
class ParameterMatrix:
    """
    4x4 parameter matrix for account-type combinations.
    Types: SAR, Normal
    Combinations: SAR→SAR, SAR→Normal, Normal→SAR, Normal→Normal
    """

    # Edge creation thresholds
    edge_thresholds: dict[tuple[str, str], float]

    # Transaction probability per type combination
    transaction_probs: dict[tuple[str, str], float]

    # Amount multipliers per type combination
    amount_ratios: dict[tuple[str, str], float]

    # Normal account special cases
    normal_high_ratio_prob: float
    normal_low_ratio_prob: float
    normal_skip_prob: float

def create_parameter_matrix(
    sar_to_sar_prob: float = 0.9,
    sar_to_normal_prob: float = 0.5,
    normal_to_sar_prob: float = 0.3,
    normal_to_normal_prob: float = 0.8,
    sar_to_sar_amount_ratio: float = 1.0,
    sar_to_normal_amount_ratio: float = 0.5,
    normal_skip_prob: float = 0.1
) -> ParameterMatrix:
    """
    Create parameter matrix for simulation.

    Enables scenarios like:
    - "Normal accounts have 10% chance to skip transactions"
    - "SAR→Normal transactions are multiplied by 0.5"
    - "Prevent >30% of Normal→SAR edges"
    """

def apply_parameter_matrix(
    sender_type: str,
    receiver_type: str,
    base_amount: float,
    matrix: ParameterMatrix,
    seed: int = None
) -> tuple[bool, float]:
    """
    Apply matrix to determine if transaction occurs and amount.

    Returns: (should_transact: bool, adjusted_amount: float)
    """
```

---

## Monitoring & Analysis Tools

### 16. Network Diameter Computation

Real-time graph analysis during simulation.

```python
def compute_network_diameter(
    transactions: list[dict],
    algorithm: str = "hyperball"
) -> dict:
    """
    Compute network diameter and path statistics.

    Returns:
    - diameter: Maximum distance between any two nodes
    - average_path_length: Mean shortest path
    - n_components: Number of connected components

    Uses HyperBall algorithm for efficiency on large graphs.
    """

def track_diameter_over_time(
    transactions: list[dict],
    interval_steps: int = 10
) -> list[dict]:
    """
    Compute diameter at regular intervals.
    Track network evolution and mixing over time.
    """
```

---

### 17. Transaction Counter Tracking

Separate counters for transaction types per step.

```python
@dataclass
class TransactionCounters:
    normal_count: int = 0
    sar_count: int = 0
    cash_in_count: int = 0
    cash_out_count: int = 0

def track_transaction_counters(
    transactions: list[dict],
    by_step: bool = True
) -> dict[int, TransactionCounters]:
    """
    Track transaction counts by type.
    Cash transactions excluded from normal/SAR counts.

    Returns per-step counter dict if by_step=True.
    """
```

---

## Utility Tools

### 18. Transaction Buffer with Flush

Efficient logging for large-scale simulations.

```python
class TransactionBuffer:
    """
    Buffer transactions in memory before writing to disk.
    Reduces I/O overhead for large simulations.
    """

    def __init__(self, buffer_limit: int = 10000, output_path: str = None):
        self.buffer: list[dict] = []
        self.buffer_limit = buffer_limit
        self.output_path = output_path

    def add(self, transaction: dict):
        """Add transaction, flush if limit reached."""
        self.buffer.append(transaction)
        if len(self.buffer) >= self.buffer_limit:
            self.flush()

    def flush(self):
        """Write buffered transactions to disk."""
        # Append to parquet/CSV
        pass

    def finalize(self):
        """Flush remaining and close."""
        self.flush()
```

---

### 19. Amount Rounding

Standardize transaction amounts to 2 decimal places.

```python
def round_transaction_amount(
    amount: float,
    decimal_places: int = 2
) -> float:
    """
    Round amount to specified decimal places.
    Applied at output time for consistency.
    """
```

---

## Pattern Type Reference (AMLSim Specific)

| ID | Type | Description | Unique to AMLSim? |
|----|------|-------------|-------------------|
| - | random_walk | Chain following graph edges | Yes |
| - | stack_3tier | Fixed 3-layer hierarchy | Yes |
| - | bipartite_homo | Strict 50-50 uniform split | Yes |
| - | forward_stateful | Index-based rotation | Partial |
| - | mutual_history | Counter-party memory | Partial |
| - | periodical_batch | Adaptive batching | Partial |

---

## Source Files (Java)

| Component | File Path |
|-----------|-----------|
| Scheduling Modes | `references/amlsim/model/aml/AMLTypology.java` |
| Targeted Amount | `references/amlsim/TargetedTransactionAmount.java` |
| Stack Pattern | `references/amlsim/model/aml/StackTypology.java` |
| Random Walk | `references/amlsim/model/aml/RandomTypology.java` |
| Bipartite | `references/amlsim/model/aml/BipartiteTypology.java` |
| Cycle w/ Margin | `references/amlsim/model/aml/CycleTypology.java` |
| Scatter-Gather | `references/amlsim/model/aml/ScatterGatherTypology.java` |
| Gather-Scatter | `references/amlsim/model/aml/GatherScatterTypology.java` |
| Parameter Matrix | `references/amlsim/model/ModelParameters.java` |
| Branch System | `references/amlsim/Branch.java` |
| Cash Models | `references/amlsim/model/cash/CashInModel.java` |
| Diameter | `references/amlsim/stat/Diameter.java` |
| SAR Account | `references/amlsim/SARAccount.java` |
| Account Groups | `references/amlsim/AccountGroup.java` |
| Transaction Repo | `references/amlsim/TransactionRepository.java` |

---

## Implementation Priority

**High Priority (Complex, High Impact):**
1. Multi-Mode Transaction Scheduling
2. Targeted Transaction Amount
3. Multi-Dimensional Parameter Matrix
4. Progressive Margin Deduction
5. Stack Typology (3-Tier)
6. Random Walk Pattern

**Medium Priority:**
7. Branch System & Cash Transactions
8. Network Diameter Computation
9. SAR Account with Alert Cycling
10. Account Group Multiplicity

**Low Priority:**
11. Step-Bounded Alert Windows
12. Decentralized Start Steps
13. Transaction Buffer
14. Amount Rounding
