from __future__ import annotations

import pytest

from src.tools.catalog import CATALOG
from src.tools.registry import (
    build_registry,
    get_tool_callable,
    load_langchain_tools,
)



def test_registry_builds_for_all_catalog_entries() -> None:
    registry = build_registry()

    assert set(registry.keys()) == set(CATALOG.keys())



def test_get_tool_callable_raises_for_unknown_id() -> None:
    with pytest.raises(KeyError):
        get_tool_callable("does_not_exist")



def test_load_langchain_tools_preserves_tool_ids() -> None:
    tools = load_langchain_tools(["create_stack_pattern"], limit=12)
    names = [tool.name for tool in tools]

    assert "create_stack_pattern" in names
    assert "schedule_transactions_multimode" in names
    assert "create_transaction" in names
