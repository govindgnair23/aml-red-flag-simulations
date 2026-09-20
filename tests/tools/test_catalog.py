from __future__ import annotations

from src.tools.catalog import CATALOG



def test_catalog_contains_expected_sources() -> None:
    sources = {spec.source for spec in CATALOG.values()}

    assert {"core", "amlgentex", "amlsim"}.issubset(sources)



def test_catalog_dependencies_reference_existing_tool_ids() -> None:
    for tool_id, spec in CATALOG.items():
        for dep in spec.depends_on:
            assert dep in CATALOG, f"{tool_id} dependency missing: {dep}"



def test_provenance_fields_present_for_reused_and_ported() -> None:
    for spec in CATALOG.values():
        if spec.implementation_mode in {"reused", "ported"}:
            assert spec.reference_path is not None
            assert spec.parity_level in {"contract", "partial", "full"}


def test_diameter_monitoring_tools_are_not_agent_cataloged() -> None:
    assert "compute_network_diameter" not in CATALOG
    assert "track_diameter_over_time" not in CATALOG
