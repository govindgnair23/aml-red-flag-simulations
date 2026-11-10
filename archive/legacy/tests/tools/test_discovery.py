from __future__ import annotations

from dataclasses import replace

import pytest

import src.tools.discovery as discovery
from src.tools.catalog import CATALOG
from src.tools.discovery import (
    get_tool_spec,
    load_tool_subset,
    resolve_dependencies,
    search_tool_catalog,
)



def test_search_ranks_fan_out_sar_tools() -> None:
    hits = search_tool_catalog(query="fan_out sar", top_k=5)
    ids = [hit["tool_id"] for hit in hits]

    assert "amlgentex_create_fan_out_pattern" in ids
    assert "amlgentex_create_sar_cycle_pattern" in ids



def test_get_tool_spec_includes_provenance_metadata() -> None:
    spec = get_tool_spec("create_random_walk_pattern")

    assert spec["implementation_mode"] == "ported"
    assert spec["reference_path"] is not None
    assert spec["parity_level"] in {"contract", "partial", "full"}


def test_get_tool_spec_raises_for_removed_diameter_tools() -> None:
    with pytest.raises(KeyError):
        get_tool_spec("compute_network_diameter")
    with pytest.raises(KeyError):
        get_tool_spec("track_diameter_over_time")


def test_search_excludes_removed_diameter_tools() -> None:
    hits = search_tool_catalog(query="diameter", top_k=10)
    ids = {hit["tool_id"] for hit in hits}

    assert "compute_network_diameter" not in ids
    assert "track_diameter_over_time" not in ids



def test_resolve_dependencies_returns_dependency_first_order() -> None:
    ordered = resolve_dependencies(["create_stack_pattern"])

    assert ordered.index("schedule_transactions_multimode") < ordered.index("create_stack_pattern")
    assert ordered.index("create_transaction") < ordered.index("create_stack_pattern")



def test_load_tool_subset_enforces_limit() -> None:
    requested = list(CATALOG.keys())[:30]
    with pytest.raises(ValueError):
        load_tool_subset(requested, limit=12)



def test_resolve_dependencies_detects_cycles(monkeypatch: pytest.MonkeyPatch) -> None:
    cycle_catalog = dict(discovery.CATALOG)
    cycle_catalog["read_contract"] = replace(
        cycle_catalog["read_contract"], depends_on=("write_contract",)
    )
    cycle_catalog["write_contract"] = replace(
        cycle_catalog["write_contract"], depends_on=("read_contract",)
    )

    monkeypatch.setattr(discovery, "CATALOG", cycle_catalog)

    with pytest.raises(ValueError):
        discovery.resolve_dependencies(["read_contract"])
