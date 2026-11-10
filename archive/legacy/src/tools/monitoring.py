"""Monitoring and analysis tools ported from AMLSim concepts."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

import networkx as nx


@dataclass
class TransactionCounters:
    """Per-step transaction counter buckets."""

    normal_count: int = 0
    sar_count: int = 0
    cash_in_count: int = 0
    cash_out_count: int = 0



def _extract_step(txn: dict[str, Any], default_step: int = 0) -> int:
    if "step" in txn:
        return int(txn["step"])
    timestamp = txn.get("timestamp")
    if timestamp is None:
        return default_step
    try:
        dt = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        return dt.toordinal()
    except ValueError:
        return default_step



def _build_graph(transactions: list[dict[str, Any]]) -> nx.Graph:
    graph = nx.Graph()
    for txn in transactions:
        src = txn.get("from_account_id")
        dst = txn.get("to_account_id")
        if src is not None:
            graph.add_node(str(src))
        if dst is not None:
            graph.add_node(str(dst))
        if src is not None and dst is not None:
            graph.add_edge(str(src), str(dst))
    return graph



def track_transaction_counters(
    transactions: list[dict[str, Any]],
    by_step: bool = True,
) -> dict[int, TransactionCounters] | TransactionCounters:
    """Track per-step transaction type counters."""
    if by_step:
        counters: dict[int, TransactionCounters] = {}
        for index, txn in enumerate(transactions):
            step = _extract_step(txn, default_step=index)
            bucket = counters.setdefault(step, TransactionCounters())
            _update_counters(bucket, txn)
        return counters

    aggregate = TransactionCounters()
    for txn in transactions:
        _update_counters(aggregate, txn)
    return aggregate



def _update_counters(counter: TransactionCounters, txn: dict[str, Any]) -> None:
    txn_type = str(txn.get("transaction_type", "")).lower()
    channel = str(txn.get("channel", "")).lower()

    if "cash" in channel and ("deposit" in txn_type or "cash_in" in txn_type):
        counter.cash_in_count += 1
    elif "cash" in channel and ("withdraw" in txn_type or "cash_out" in txn_type):
        counter.cash_out_count += 1
    elif "sar" in txn_type or "alert" in txn_type:
        counter.sar_count += 1
    else:
        counter.normal_count += 1



def compute_network_diameter(
    transactions: list[dict[str, Any]],
    algorithm: str = "hyperball",
) -> dict[str, Any]:
    """Compute diameter and path stats on current transaction graph."""
    _ = algorithm  # Placeholder for future algorithm switch.

    graph = _build_graph(transactions)
    if graph.number_of_nodes() == 0:
        return {
            "diameter": 0,
            "average_path_length": 0.0,
            "n_components": 0,
            "largest_component_size": 0,
        }

    components = [graph.subgraph(nodes).copy() for nodes in nx.connected_components(graph)]
    n_components = len(components)
    largest = max(components, key=lambda g: g.number_of_nodes())

    if largest.number_of_nodes() <= 1:
        diameter = 0
        avg_path = 0.0
    else:
        diameter = int(nx.diameter(largest))
        avg_path = float(nx.average_shortest_path_length(largest))

    return {
        "diameter": diameter,
        "average_path_length": avg_path,
        "n_components": n_components,
        "largest_component_size": largest.number_of_nodes(),
    }



def track_diameter_over_time(
    transactions: list[dict[str, Any]],
    interval_steps: int = 10,
) -> list[dict[str, Any]]:
    """Track network diameter on incremental transaction windows."""
    if interval_steps <= 0:
        raise ValueError("interval_steps must be > 0")

    with_steps = [
        {
            **txn,
            "_step": _extract_step(txn, default_step=index),
        }
        for index, txn in enumerate(transactions)
    ]
    with_steps.sort(key=lambda item: item["_step"])

    if not with_steps:
        return []

    min_step = with_steps[0]["_step"]
    max_step = with_steps[-1]["_step"]

    snapshots: list[dict[str, Any]] = []
    cutoff = min_step
    while cutoff <= max_step:
        subset = [
            {key: value for key, value in txn.items() if key != "_step"}
            for txn in with_steps
            if txn["_step"] <= cutoff
        ]
        stats = compute_network_diameter(subset)
        stats["step"] = cutoff
        snapshots.append(stats)
        cutoff += interval_steps

    if snapshots[-1]["step"] != max_step:
        subset = [
            {key: value for key, value in txn.items() if key != "_step"}
            for txn in with_steps
        ]
        stats = compute_network_diameter(subset)
        stats["step"] = max_step
        snapshots.append(stats)

    return snapshots



def serialize_counters(counters: dict[int, TransactionCounters]) -> dict[int, dict[str, int]]:
    """Convert counter dataclasses to plain dict payloads for downstream tools."""
    return {step: asdict(bucket) for step, bucket in counters.items()}
