# AMLgentex Simulation Techniques

This document outlines simulation techniques from the `amlgentex` framework that can be exposed as functions/tools for a coding agent.

---

## Overview

The AMLgentex framework operates in two phases:
1. **Spatial Simulation** - Generates the transaction network graph (who can transact with whom)
2. **Temporal Simulation** - Executes transactions over time following behavioral patterns

---

## Spatial Simulation Tools

### 1. Generate Scale-Free Degree Distribution

Generates realistic power-law degree distributions for transaction networks.

```python
def generate_scalefree_degrees(
    n_accounts: int,
    mean_degree: float,
    kmin: int = 1,
    kmax: int = None,
    seed: int = None
) -> tuple[np.ndarray, np.ndarray]:
    """
    Generate in-degree and out-degree sequences using truncated
    discrete power-law with exponential cutoff.

    Returns: (in_degrees, out_degrees)
    """
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `n_accounts` | int | Number of accounts in the network |
| `mean_degree` | float | Target average degree (connections per account) |
| `kmin` | int | Minimum degree value (default: 1) |
| `kmax` | int | Maximum degree value (default: n_accounts) |
| `seed` | int | Random seed for reproducibility |

---

### 2. Generate Transaction Graph

Builds the transaction network structure with edges and transaction parameters.

```python
def generate_transaction_graph(
    in_degrees: np.ndarray,
    out_degrees: np.ndarray,
    transaction_types: list[str],
    amount_params: dict,
    seed: int = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Create directed configuration model network with transaction metadata.

    Returns: (transactions_df, accounts_df)
    """
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `in_degrees` | np.ndarray | In-degree sequence from degree generator |
| `out_degrees` | np.ndarray | Out-degree sequence from degree generator |
| `transaction_types` | list[str] | Types of transactions (e.g., ["TRANSFER", "CASH"]) |
| `amount_params` | dict | Contains mean, std, min, max for amounts |
| `seed` | int | Random seed for reproducibility |

---

### 3. Assign Demographics

Assigns realistic KYC attributes to accounts based on network structure.

```python
def assign_demographics(
    accounts_df: pd.DataFrame,
    transactions_df: pd.DataFrame,
    age_distribution: str = "scb",
    city_propagation: bool = True,
    seed: int = None
) -> pd.DataFrame:
    """
    Assign KYC attributes: age, salary, balance, city.

    - Age: Sampled from population distribution
    - Salary: Log-normal conditional on age
    - Balance: Derived from salary + structural position + noise
    - City: Network propagation for geographic clustering
    """
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `accounts_df` | pd.DataFrame | Account data from graph generator |
| `transactions_df` | pd.DataFrame | Transaction edges for network analysis |
| `age_distribution` | str | Distribution source (default: "scb" population) |
| `city_propagation` | bool | Use network propagation for city assignment |
| `seed` | int | Random seed for reproducibility |

---

### 4. Select Money Laundering Accounts

Selects accounts for SAR patterns based on network structural properties.

```python
def select_ml_accounts(
    transactions_df: pd.DataFrame,
    n_accounts_needed: int,
    participation_decay: float = 0.3,
    seed_strategy: str = "degree",
    weights: dict = None,
    seed: int = None
) -> list[int]:
    """
    Select accounts biased by structural importance:
    - Degree: Hub accounts with many connections
    - Betweenness: Bridge accounts linking communities
    - PageRank: Accounts receiving from important nodes
    """
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `transactions_df` | pd.DataFrame | Transaction network edges |
| `n_accounts_needed` | int | Number of ML accounts to select |
| `participation_decay` | float | Controls multi-pattern participation (0.1-1.0) |
| `seed_strategy` | str | Strategy: "degree", "betweenness", or "pagerank" |
| `weights` | dict | Structural weights: {degree: 0.3, betweenness: 0.2, pagerank: 0.3} |
| `seed` | int | Random seed for reproducibility |

---

## Temporal Simulation Tools

### 5. Execute Account Behavior

Simulates individual account behaviors over time.

```python
def execute_account_behavior(
    account_id: int,
    step: int,
    behavior_params: dict
) -> list[dict]:
    """
    Execute account behaviors for one time step:
    - Salary income (fixed 28-day cycle)
    - Random income (probabilistic)
    - Monthly expenses (fixed 28-day cycle)
    - Random spending (balance-driven via sigmoid)
    - Phone changes
    - Bank changes
    """
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `prob_income` | float | Probability of random income event [0,1] |
| `mean_income` | float | Mean income amount |
| `std_income` | float | Std deviation of income |
| `mean_outcome` | float | Mean expense amount |
| `std_outcome` | float | Std deviation of expenses |
| `mean_phone_change_frequency` | float | Expected days between phone changes |
| `mean_bank_change_frequency` | float | Expected days between bank changes |
| `n_steps_balance_history` | int | Steps for balance history (default: 28) |

---

## Normal Transaction Pattern Tools

### 6. Single Transaction Pattern

One-time bilateral transaction between two accounts.

```python
def create_single_pattern(
    sender: int,
    receiver: int,
    amount_params: dict,
    start_step: int,
    seed: int = None
) -> dict:
    """Create a single one-time transaction between two accounts."""
```

---

### 7. Fan-In Pattern

Multiple senders to one receiver (aggregation).

```python
def create_fan_in_pattern(
    senders: list[int],
    receiver: int,
    amount_params: dict,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    seed: int = None
) -> list[dict]:
    """Create multiple transactions converging to one account."""
```

---

### 8. Fan-Out Pattern

One sender to multiple receivers (distribution).

```python
def create_fan_out_pattern(
    sender: int,
    receivers: list[int],
    amount_params: dict,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    seed: int = None
) -> list[dict]:
    """Create transactions distributing from one account to many."""
```

---

### 9. Forward/Chain Pattern

Sequential chain of transactions (A→B→C→D).

```python
def create_forward_pattern(
    accounts: list[int],
    amount_params: dict,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    seed: int = None
) -> list[dict]:
    """Create sequential chain of transactions through accounts."""
```

---

### 10. Mutual Pattern

Bidirectional loan-repayment pattern.

```python
def create_mutual_pattern(
    account_a: int,
    account_b: int,
    loan_amount: float,
    repayment_ratio: float = 1.0,
    duration_steps: int = 30,
    seed: int = None
) -> list[dict]:
    """Create loan-repayment pattern: A→B then B→A."""
```

---

### 11. Periodical Pattern

Regular recurring transfers at configurable intervals.

```python
def create_periodical_pattern(
    sender: int,
    receiver: int,
    amount_params: dict,
    interval_steps: int,
    n_occurrences: int,
    start_step: int,
    seed: int = None
) -> list[dict]:
    """Create recurring transfers at fixed intervals."""
```

---

## SAR (Suspicious Activity) Pattern Tools

### 12. SAR Fan-Out Pattern

Main account distributes funds to multiple members (layering stage).

```python
def create_sar_fan_out(
    main_account: int,
    members: list[int],
    total_amount: float,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    margin_ratio: float = 0.1,
    seed: int = None
) -> list[dict]:
    """
    SAR pattern: Main account distributes to members.
    Model Type ID: 1
    """
```

---

### 13. SAR Fan-In Pattern

Members aggregate funds to main account (integration stage).

```python
def create_sar_fan_in(
    members: list[int],
    main_account: int,
    total_amount: float,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    margin_ratio: float = 0.1,
    seed: int = None
) -> list[dict]:
    """
    SAR pattern: Members send to aggregation account.
    Model Type ID: 2
    """
```

---

### 14. SAR Cycle Pattern

Circular transactions through all members.

```python
def create_sar_cycle(
    members: list[int],
    amount_per_hop: float,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    margin_ratio: float = 0.1,
    seed: int = None
) -> list[dict]:
    """
    SAR pattern: Circular chain A→B→C→...→A.
    Model Type ID: 3
    """
```

---

### 15. SAR Bipartite Pattern

Transactions between two distinct groups.

```python
def create_sar_bipartite(
    group_a: list[int],
    group_b: list[int],
    total_amount: float,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    seed: int = None
) -> list[dict]:
    """
    SAR pattern: Transactions between two groups.
    Model Type ID: 4
    """
```

---

### 16. SAR Stack Pattern

Layered transactions with amount splitting (layering).

```python
def create_sar_stack(
    layers: list[list[int]],
    initial_amount: float,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    margin_ratio: float = 0.1,
    seed: int = None
) -> list[dict]:
    """
    SAR pattern: Stacked layers with progressive amount splitting.
    Useful for simulating layering stage of money laundering.
    Model Type ID: 5
    """
```

---

### 17. SAR Scatter-Gather Pattern

Dispersion then convergence (originators → intermediaries → beneficiaries).

```python
def create_sar_scatter_gather(
    originators: list[int],
    intermediaries: list[int],
    beneficiaries: list[int],
    total_amount: float,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    margin_ratio: float = 0.1,
    seed: int = None
) -> list[dict]:
    """
    SAR pattern: Funds scatter from originators through
    intermediaries then gather to beneficiaries.
    Model Type ID: 6
    """
```

---

### 18. SAR Gather-Scatter Pattern

Convergence then dispersion (sources → hubs → targets).

```python
def create_sar_gather_scatter(
    sources: list[int],
    hubs: list[int],
    targets: list[int],
    total_amount: float,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    margin_ratio: float = 0.1,
    seed: int = None
) -> list[dict]:
    """
    SAR pattern: Funds gather from sources to hubs
    then scatter to targets.
    Model Type ID: 7
    """
```

---

### 19. SAR Random Pattern

Unstructured random transactions between members.

```python
def create_sar_random(
    members: list[int],
    n_transactions: int,
    amount_params: dict,
    duration_params: dict,
    burstiness_bias: float = 0.0,
    seed: int = None
) -> list[dict]:
    """
    SAR pattern: Random unstructured transactions.
    Model Type ID: 8
    """
```

---

## Timing & Scheduling Tools

### 20. Pattern Scheduler

Controls temporal distribution of transactions within patterns.

```python
def schedule_pattern(
    n_transactions: int,
    start_step: int,
    duration: int,
    burstiness_level: int = None,
    burstiness_bias: float = 0.0,
    seed: int = None
) -> list[int]:
    """
    Schedule transaction steps using beta distributions.

    Burstiness Levels:
    - 1: Uniform Beta(1,1) - evenly spaced
    - 2: Regular Beta(2,2) - slightly variable
    - 3: Early Cluster Beta(0.5,3) - concentrated early
    - 4: Bimodal Beta(0.1,5) - tight clusters with gaps
    """
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `n_transactions` | int | Number of transactions to schedule |
| `start_step` | int | Starting time step |
| `duration` | int | Duration in steps |
| `burstiness_level` | int | Fixed level 1-4 (overrides bias) |
| `burstiness_bias` | float | Bias parameter [-2.0, 2.0] |
| `seed` | int | Random seed for reproducibility |

---

### 21. Sample Duration

Generate pattern duration from log-normal distribution.

```python
def sample_duration(
    mean_duration: float,
    std_duration: float,
    min_duration: int = 1,
    seed: int = None
) -> int:
    """
    Sample duration using log-normal distribution.

    Conversion (linear → log-space):
    variance = std^2
    mu = log(mean^2 / sqrt(mean^2 + variance))
    sigma = sqrt(log(1 + variance / mean^2))
    """
```

---

## Amount Generation Tools

### 22. Sample Transaction Amount

Generate transaction amounts using truncated normal distribution.

```python
def sample_amount(
    mean: float,
    std: float,
    min_amount: float,
    max_amount: float,
    available_balance: float = None,
    balance_cap_ratio: float = 0.9,
    seed: int = None
) -> float:
    """
    Sample amount from truncated normal distribution.
    Optionally capped by available balance (90% default).
    """
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `mean` | float | Mean transaction amount |
| `std` | float | Standard deviation |
| `min_amount` | float | Minimum allowed amount |
| `max_amount` | float | Maximum allowed amount |
| `available_balance` | float | Account balance for capping |
| `balance_cap_ratio` | float | Max ratio of balance to use (default: 0.9) |

---

## Utility Tools

### 23. Calculate Spending Probability

Balance-driven spending propensity using sigmoid function.

```python
def calculate_spending_probability(
    current_balance: float,
    balance_history: list[float],
    n_steps: int = 28
) -> float:
    """
    Calculate spending probability based on balance deviation.

    mean_balance = average(balance_history[last n_steps])
    x = (current_balance - mean_balance) / mean_balance
    probability = sigmoid(x) = 1 / (1 + exp(-x))
    """
```

---

### 24. Inject Illicit Funds

Pre-load accounts with funds to enable SAR pattern execution.

```python
def inject_illicit_funds(
    accounts: list[int],
    amounts: list[float],
    step: int = 0,
    source: str = "EXTERNAL"
) -> list[dict]:
    """
    Inject initial funds into accounts for SAR patterns.
    Ensures accounts have sufficient balance for transactions.
    """
```

---

## Pattern Type Reference

| ID | Type | Description |
|----|------|-------------|
| 0 | generic | Account behavior, initial balance, income, spending |
| 1 | sar_fan_out | Main account distributes to members |
| 2 | sar_fan_in | Members aggregate to main account |
| 3 | sar_cycle | Circular transactions through members |
| 4 | sar_bipartite | Transactions between two groups |
| 5 | sar_stack | Layered amount splitting |
| 6 | sar_scatter_gather | Disperse then converge |
| 7 | sar_gather_scatter | Converge then disperse |
| 8 | sar_random | Unstructured random transactions |
| 10 | normal_single | One-time bilateral transaction |
| 11 | normal_fan_in | Multiple senders to one receiver |
| 12 | normal_fan_out | One sender to multiple receivers |
| 13 | normal_forward | Sequential chain |
| 14 | normal_mutual | Loan-repayment bidirectional |
| 15 | normal_periodical | Recurring at fixed intervals |

---

## Source Files

| Component | File Path |
|-----------|-----------|
| Main Generator | `references/amlgentex/generator.py` |
| Simulator | `references/amlgentex/temporal_simulation/simulator.py` |
| Account Behavior | `references/amlgentex/temporal_simulation/account.py` |
| Alert Patterns | `references/amlgentex/temporal_simulation/alert_patterns.py` |
| Normal Models | `references/amlgentex/temporal_simulation/normal_models.py` |
| Graph Generator | `references/amlgentex/spatial_simulation/transaction_graph_generator.py` |
| Degree Distribution | `references/amlgentex/spatial_simulation/generate_scalefree.py` |
| Demographics | `references/amlgentex/spatial_simulation/demographics_assigner.py` |
| ML Account Selector | `references/amlgentex/spatial_simulation/ml_account_selector.py` |
| Utilities | `references/amlgentex/temporal_simulation/utils.py` |
