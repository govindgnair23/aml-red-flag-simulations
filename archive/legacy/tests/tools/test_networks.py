from __future__ import annotations

import pytest

from src.tools.networks import create_network_topology


@pytest.mark.parametrize(
    ("topology", "params", "expected_min_edges"),
    [
        ("funnel", {"source_count": 3, "sink_count": 1}, 3),
        ("fan_out", {"source_count": 1, "sink_count": 4}, 4),
        ("chain", {"node_count": 5}, 4),
        ("hub_spoke", {"hub_count": 1, "spoke_count": 4}, 4),
        ("round_trip", {"node_count": 4}, 4),
        ("bipartite", {"layer1_count": 2, "layer2_count": 3}, 6),
    ],
)
def test_topologies_produce_structure(
    topology: str,
    params: dict[str, int],
    expected_min_edges: int,
) -> None:
    payload = create_network_topology(topology, params, seed=7)

    assert payload["topology"] == topology
    assert len(payload["nodes"]) >= 2
    assert len(payload["edges"]) >= expected_min_edges


def test_invalid_topology_raises() -> None:
    with pytest.raises(ValueError):
        create_network_topology("mesh", {}, seed=1)
