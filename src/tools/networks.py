"""Network topology construction helpers."""

from __future__ import annotations

from typing import Any


def _make_nodes(prefix: str, count: int, role: str) -> list[dict[str, Any]]:
    return [{"id": f"{prefix}_{index + 1:03d}", "role": role} for index in range(count)]


def create_network_topology(
    topology_type: str,
    params: dict[str, Any],
    seed: int | None = None,
) -> dict[str, Any]:
    """Create a deterministic structural topology definition."""
    _ = seed  # Reserved for future randomized topology variants.

    t = topology_type.strip().lower()
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []

    if t == "funnel":
        source_count = int(params.get("source_count", 4))
        sink_count = int(params.get("sink_count", 1))
        if source_count < 1 or sink_count < 1:
            raise ValueError("funnel requires source_count >= 1 and sink_count >= 1")
        sources = _make_nodes("src", source_count, "source")
        sinks = _make_nodes("sink", sink_count, "sink")
        nodes = sources + sinks
        for source in sources:
            for sink in sinks:
                edges.append({"from": source["id"], "to": sink["id"]})

    elif t == "fan_out":
        source_count = int(params.get("source_count", 1))
        sink_count = int(params.get("sink_count", 4))
        if source_count < 1 or sink_count < 1:
            raise ValueError("fan_out requires source_count >= 1 and sink_count >= 1")
        sources = _make_nodes("src", source_count, "source")
        sinks = _make_nodes("dst", sink_count, "sink")
        nodes = sources + sinks
        for source in sources:
            for sink in sinks:
                edges.append({"from": source["id"], "to": sink["id"]})

    elif t == "chain":
        node_count = int(params.get("node_count", 4))
        if node_count < 2:
            raise ValueError("chain requires node_count >= 2")
        nodes = _make_nodes("node", node_count, "chain")
        for index in range(node_count - 1):
            edges.append({"from": nodes[index]["id"], "to": nodes[index + 1]["id"]})

    elif t == "hub_spoke":
        hub_count = int(params.get("hub_count", 1))
        spoke_count = int(params.get("spoke_count", 6))
        if hub_count < 1 or spoke_count < 1:
            raise ValueError("hub_spoke requires hub_count >= 1 and spoke_count >= 1")
        hubs = _make_nodes("hub", hub_count, "hub")
        spokes = _make_nodes("spoke", spoke_count, "spoke")
        nodes = hubs + spokes
        for hub in hubs:
            for spoke in spokes:
                edges.append({"from": hub["id"], "to": spoke["id"]})

    elif t == "round_trip":
        node_count = int(params.get("node_count", 4))
        if node_count < 3:
            raise ValueError("round_trip requires node_count >= 3")
        nodes = _make_nodes("node", node_count, "cycle")
        for index in range(node_count):
            edges.append(
                {
                    "from": nodes[index]["id"],
                    "to": nodes[(index + 1) % node_count]["id"],
                }
            )

    elif t == "bipartite":
        layer1_count = int(params.get("layer1_count", 3))
        layer2_count = int(params.get("layer2_count", 3))
        if layer1_count < 1 or layer2_count < 1:
            raise ValueError("bipartite requires layer1_count >= 1 and layer2_count >= 1")
        left = _make_nodes("l1", layer1_count, "originator")
        right = _make_nodes("l2", layer2_count, "beneficiary")
        nodes = left + right
        for origin in left:
            for beneficiary in right:
                edges.append({"from": origin["id"], "to": beneficiary["id"]})

    else:
        raise ValueError(
            "Unsupported topology type. Expected one of funnel, fan_out, chain, hub_spoke, "
            "round_trip, bipartite"
        )

    return {
        "topology": t,
        "nodes": nodes,
        "edges": edges,
    }
