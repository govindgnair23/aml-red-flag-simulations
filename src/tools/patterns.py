"""Pattern and amount tools from AMLgentex (reused) and AMLSim (ported)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Callable

import networkx as nx
import numpy as np

from src.tools.distributions import sample_distribution
from src.tools.reference_loader import load_reference_module
from src.tools.scheduling import (
    SchedulingMode,
    amlgentex_burst_schedule,
    schedule_transactions_multimode,
)
from src.tools.transactions import create_transaction

_scalefree_module = load_reference_module(
    "references/amlgentex/spatial_simulation/generate_scalefree.py",
    "amlgentex_generate_scalefree",
)
_selector_module = load_reference_module(
    "references/amlgentex/spatial_simulation/ml_account_selector.py",
    "amlgentex_ml_selector",
)

discrete_powerlaw_degree_distribution = _scalefree_module.discrete_powerlaw_degree_distribution
weighted_choice_simple = _selector_module.weighted_choice_simple



def _timestamp_for_step(step: int, base: datetime | None = None) -> str:
    anchor = base or datetime(2026, 1, 1, tzinfo=UTC)
    return (anchor + timedelta(days=step)).isoformat().replace("+00:00", "Z")



def amlgentex_generate_scalefree_topology(
    n_accounts: int,
    mean_degree: float,
    kmin: int = 1,
    kmax: int | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    """Reuse AMLgentex truncated discrete power-law degree generator."""
    values, counts, stats = discrete_powerlaw_degree_distribution(
        n=n_accounts,
        kmin=kmin,
        kmax=kmax,
        average_degree=mean_degree,
        seed=seed if seed is not None else 0,
    )
    degree_pairs = [
        {
            "in_degree": int(value_pair[0]),
            "out_degree": int(value_pair[1]),
            "count": int(count),
        }
        for value_pair, count in zip(values.tolist(), counts.tolist(), strict=True)
    ]
    return {"degree_pairs": degree_pairs, "stats": stats}



def amlgentex_select_ml_accounts(
    transactions: list[dict[str, Any]],
    n_accounts_needed: int,
    seed_strategy: str = "degree",
    seed: int | None = None,
) -> list[str]:
    """Select likely ML accounts using structural scores."""
    if n_accounts_needed < 0:
        raise ValueError("n_accounts_needed must be >= 0")

    graph = nx.DiGraph()
    for txn in transactions:
        src = txn.get("from_account_id")
        dst = txn.get("to_account_id")
        if src is not None:
            graph.add_node(str(src))
        if dst is not None:
            graph.add_node(str(dst))
        if src is not None and dst is not None:
            graph.add_edge(str(src), str(dst))

    if graph.number_of_nodes() == 0 or n_accounts_needed == 0:
        return []

    strategy = seed_strategy.lower()
    if strategy == "degree":
        scores = {node: float(graph.degree(node)) for node in graph.nodes}
    elif strategy == "betweenness":
        scores = nx.betweenness_centrality(graph)
    elif strategy == "pagerank":
        scores = nx.pagerank(graph)
    else:
        raise ValueError("seed_strategy must be one of degree, betweenness, pagerank")

    nodes = sorted(scores.keys())
    weights = np.array([max(0.0, float(scores[node])) for node in nodes], dtype=float)
    if weights.sum() == 0:
        weights = np.ones_like(weights)

    rng = np.random.default_rng(seed)
    selected: list[str] = []
    available_nodes = nodes.copy()
    available_weights = weights.copy()

    picks = min(n_accounts_needed, len(nodes))
    for _ in range(picks):
        probs = available_weights / available_weights.sum()
        choice_idx = int(rng.choice(len(available_nodes), p=probs))
        selected.append(available_nodes.pop(choice_idx))
        available_weights = np.delete(available_weights, choice_idx)
        if available_weights.size == 0:
            break

    return selected



def amlgentex_weighted_choice(
    candidates: list[str],
    weights: list[float],
    seed: int | None = None,
) -> str:
    """Reuse AMLgentex weighted choice helper with optional deterministic seeding."""
    if seed is None:
        return str(weighted_choice_simple(candidates, weights))

    prior_state = np.random.get_state()
    np.random.seed(seed)
    try:
        chosen = weighted_choice_simple(candidates, weights)
    finally:
        np.random.set_state(prior_state)
    return str(chosen)



def amlgentex_create_fan_out_pattern(
    sender: str,
    receivers: list[str],
    amount_params: dict[str, Any],
    start_step: int,
    end_step: int,
    burstiness_level: int = 2,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Reuse AMLgentex burst scheduling with normalized transaction output."""
    if not receivers:
        return []

    steps = amlgentex_burst_schedule(
        start_step=start_step,
        end_step=end_step,
        num_transactions=len(receivers),
        burstiness_level=burstiness_level,
        seed=seed,
    )
    samples = sample_distribution(
        family="truncated_normal",
        params={
            "mu": amount_params.get("mean", amount_params.get("mu", 1000.0)),
            "sigma": amount_params.get("std", amount_params.get("sigma", 100.0)),
            "lower": amount_params.get("min", amount_params.get("lower", 1.0)),
            "upper": amount_params.get("max", amount_params.get("upper", 10_000.0)),
        },
        count=len(receivers),
        seed=seed,
    )

    txns: list[dict[str, Any]] = []
    for receiver, step, amount in zip(receivers, steps, samples, strict=True):
        txns.append(
            create_transaction(
                from_account_id=sender,
                to_account_id=receiver,
                amount=float(amount),
                timestamp=_timestamp_for_step(step),
                channel="transfer",
                transaction_type="fan_out",
            )
        )
    return txns



def generate_targeted_amount(
    target_amount: float,
    min_amount: float,
    max_amount: float,
    seed: int | None = None,
) -> float:
    """Port AMLSim target-aware amount generation behavior."""
    if min_amount > max_amount:
        raise ValueError("min_amount must be <= max_amount")

    upper = target_amount if target_amount < max_amount else max_amount
    lower = target_amount if target_amount < min_amount else min_amount

    if (upper - lower) <= 0:
        return float(target_amount)
    if (target_amount - lower) <= 100:
        return float(target_amount)

    rng = np.random.default_rng(seed)
    return float(lower + rng.random() * (upper - lower))



def apply_margin_deduction(
    amount: float,
    margin_ratio: float,
    n_hops: int = 1,
) -> tuple[float, float]:
    """Apply progressive margin deduction across one or more hops."""
    if amount < 0:
        raise ValueError("amount must be >= 0")
    if not 0 <= margin_ratio < 1:
        raise ValueError("margin_ratio must be in [0, 1)")
    if n_hops < 1:
        raise ValueError("n_hops must be >= 1")

    final_amount = float(amount * ((1 - margin_ratio) ** n_hops))
    margin_total = float(amount - final_amount)
    return final_amount, margin_total



def calculate_cycle_amounts(
    initial_amount: float,
    n_members: int,
    margin_ratio: float,
) -> list[float]:
    """Compute progressive cycle amounts under a fixed margin ratio."""
    if n_members < 1:
        raise ValueError("n_members must be >= 1")

    amounts = [float(initial_amount)]
    current = float(initial_amount)
    for _ in range(1, n_members):
        current, _ = apply_margin_deduction(current, margin_ratio, n_hops=1)
        amounts.append(current)
    return amounts



def create_random_walk_pattern(
    start_account: str,
    graph_edges: dict[str, list[str]],
    n_steps: int,
    amount_generator: Callable[[float, float, float, int | None], float] | None = None,
    duration_params: dict[str, Any] | None = None,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Port AMLSim random-walk typology behavior."""
    if n_steps < 0:
        raise ValueError("n_steps must be >= 0")
    if n_steps == 0:
        return []

    params = duration_params or {}
    start_step = int(params.get("start_step", 0))
    end_step = int(params.get("end_step", max(start_step + n_steps, start_step + 1)))

    steps = schedule_transactions_multimode(
        n_transactions=n_steps,
        start_step=start_step,
        end_step=end_step,
        mode=SchedulingMode.RANDOM_INTERVAL,
        seed=seed,
    )

    rng = np.random.default_rng(seed)
    target = float(params.get("target_amount", 1_000.0))
    min_amount = float(params.get("min_amount", 10.0))
    max_amount = float(params.get("max_amount", 20_000.0))

    current = start_account
    txns: list[dict[str, Any]] = []
    for index, step in enumerate(steps):
        neighbors = graph_edges.get(current, [])
        if not neighbors:
            break
        nxt = str(rng.choice(neighbors))

        if amount_generator is None:
            amount = generate_targeted_amount(target, min_amount, max_amount, seed=(seed or 0) + index)
        else:
            amount = float(amount_generator(target, min_amount, max_amount, (seed or 0) + index))

        txns.append(
            create_transaction(
                from_account_id=current,
                to_account_id=nxt,
                amount=amount,
                timestamp=_timestamp_for_step(step),
                channel="transfer",
                transaction_type="random_walk",
            )
        )
        current = nxt

    return txns



def create_stack_pattern(
    members: list[str],
    total_amount: float,
    duration_params: dict[str, Any],
    margin_ratio: float = 0.1,
    scheduling_mode: SchedulingMode = SchedulingMode.RANDOM_INTERVAL,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Port AMLSim stack typology with three layered tiers."""
    if len(members) < 3:
        raise ValueError("stack pattern requires at least 3 members")

    tier_size = max(1, len(members) // 3)
    originators = members[:tier_size]
    intermediaries = members[tier_size : 2 * tier_size]
    beneficiaries = members[2 * tier_size :]

    if not intermediaries or not beneficiaries:
        raise ValueError("stack pattern requires non-empty intermediary and beneficiary tiers")

    edges: list[tuple[str, str]] = []
    for origin in originators:
        for inter in intermediaries:
            edges.append((origin, inter))
    for inter in intermediaries:
        for beneficiary in beneficiaries:
            edges.append((inter, beneficiary))

    steps = schedule_transactions_multimode(
        n_transactions=len(edges),
        start_step=int(duration_params.get("start_step", 0)),
        end_step=int(duration_params.get("end_step", len(edges) + 1)),
        mode=scheduling_mode,
        seed=seed,
    )

    base_amount = total_amount / max(1, len(edges))
    txns: list[dict[str, Any]] = []
    for index, ((src, dst), step) in enumerate(zip(edges, steps, strict=True)):
        hop_amount, _ = apply_margin_deduction(base_amount, margin_ratio, n_hops=index // max(1, len(intermediaries)) + 1)
        txns.append(
            create_transaction(
                from_account_id=src,
                to_account_id=dst,
                amount=hop_amount,
                timestamp=_timestamp_for_step(step),
                channel="transfer",
                transaction_type="stack",
            )
        )

    return txns



def create_bipartite_homogeneous(
    members: list[str],
    total_amount: float,
    duration_params: dict[str, Any],
    scheduling_mode: SchedulingMode = SchedulingMode.RANDOM_INTERVAL,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Port AMLSim bipartite homogeneous typology."""
    if len(members) < 2:
        raise ValueError("bipartite homogeneous pattern requires at least 2 members")

    split = len(members) // 2
    originators = members[:split]
    beneficiaries = members[split:]
    if not originators or not beneficiaries:
        raise ValueError("bipartite homogeneous pattern requires non-empty partitions")

    edges = [(src, dst) for src in originators for dst in beneficiaries]
    steps = schedule_transactions_multimode(
        n_transactions=len(edges),
        start_step=int(duration_params.get("start_step", 0)),
        end_step=int(duration_params.get("end_step", len(edges) + 1)),
        mode=scheduling_mode,
        seed=seed,
    )

    per_edge_amount = total_amount / max(1, len(edges))
    txns: list[dict[str, Any]] = []
    for (src, dst), step in zip(edges, steps, strict=True):
        txns.append(
            create_transaction(
                from_account_id=src,
                to_account_id=dst,
                amount=per_edge_amount,
                timestamp=_timestamp_for_step(step),
                channel="transfer",
                transaction_type="bipartite_homogeneous",
            )
        )

    return txns



def amlgentex_create_sar_cycle_pattern(
    members: list[str],
    total_amount: float,
    start_step: int,
    end_step: int,
    margin_ratio: float = 0.05,
    burstiness_level: int = 3,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Reuse AMLgentex-style burst scheduling for a SAR cycle pattern."""
    if len(members) < 2:
        raise ValueError("members must contain at least two accounts")

    schedule = amlgentex_burst_schedule(
        start_step=start_step,
        end_step=end_step,
        num_transactions=len(members),
        burstiness_level=burstiness_level,
        seed=seed,
    )

    amounts = calculate_cycle_amounts(total_amount, len(members), margin_ratio)
    txns: list[dict[str, Any]] = []

    for index, step in enumerate(schedule):
        src = members[index]
        dst = members[(index + 1) % len(members)]
        txns.append(
            create_transaction(
                from_account_id=src,
                to_account_id=dst,
                amount=amounts[index],
                timestamp=_timestamp_for_step(step),
                channel="transfer",
                transaction_type="sar_cycle",
            )
        )

    return txns
