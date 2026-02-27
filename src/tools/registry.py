"""Callable registry for tool execution and LangChain exposure."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any, Callable

from src.tools.catalog import CATALOG


@dataclass
class SimpleToolAdapter:
    """Fallback tool adapter when LangChain wrappers are unavailable."""

    name: str
    description: str
    func: Callable[..., Any]

    def invoke(self, input_data: dict[str, Any] | Any) -> Any:
        if isinstance(input_data, dict):
            return self.func(**input_data)
        return self.func(input_data)



def build_registry() -> dict[str, Callable[..., Any]]:
    """Build callable registry from catalog module/callable metadata."""
    registry: dict[str, Callable[..., Any]] = {}

    for tool_id, spec in CATALOG.items():
        module = importlib.import_module(spec.module_path)
        callable_obj = getattr(module, spec.callable_name)
        if not callable(callable_obj):
            raise TypeError(
                f"Catalog entry {tool_id} resolved to non-callable {spec.module_path}.{spec.callable_name}"
            )
        registry[tool_id] = callable_obj

    return registry


REGISTRY: dict[str, Callable[..., Any]] = build_registry()



def get_tool_callable(tool_id: str) -> Callable[..., Any]:
    """Return a registered callable for the provided tool id."""
    try:
        return REGISTRY[tool_id]
    except KeyError as exc:
        available = ", ".join(sorted(REGISTRY.keys()))
        raise KeyError(f"Unknown tool_id '{tool_id}'. Available tools: {available}") from exc



def load_langchain_tools(tool_ids: list[str], limit: int = 12) -> list[Any]:
    """Load dependency-resolved subset and wrap as LangChain tools."""
    from src.tools.discovery import load_tool_subset, resolve_dependencies

    ordered_ids = resolve_dependencies(tool_ids)
    callables = load_tool_subset(tool_ids=tool_ids, limit=limit)

    try:
        from langchain_core.tools import StructuredTool
    except Exception:
        StructuredTool = None  # type: ignore[assignment]

    wrapped: list[Any] = []
    for tool_id, callable_obj in zip(ordered_ids, callables, strict=True):
        description = CATALOG[tool_id].description
        if StructuredTool is not None:
            wrapped.append(
                StructuredTool.from_function(
                    func=callable_obj,
                    name=tool_id,
                    description=description,
                )
            )
        else:
            wrapped.append(SimpleToolAdapter(name=tool_id, description=description, func=callable_obj))

    return wrapped
