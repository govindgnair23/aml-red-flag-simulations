"""Catalog search and dependency-resolved tool subset loading."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from src.tools.catalog import CATALOG

DEFAULT_SUBSET_LIMIT = 12
HARD_SUBSET_LIMIT = 20



def _tokenize_query(query: str) -> list[str]:
    return [token for token in query.lower().split() if token]



def _passes_filters(
    spec: Any,
    source: str | None,
    category: str | None,
    implementation_mode: str | None,
    tags: list[str] | None,
) -> bool:
    if source and spec.source != source:
        return False
    if category and spec.category != category:
        return False
    if implementation_mode and spec.implementation_mode != implementation_mode:
        return False
    if tags:
        requested = {tag.lower() for tag in tags}
        spec_tags = {tag.lower() for tag in spec.tags}
        if not requested.issubset(spec_tags):
            return False
    return True



def _score_spec(spec: Any, query: str, tags: list[str] | None) -> int:
    score = 0
    query_lc = query.strip().lower()
    tokens = _tokenize_query(query_lc)

    if query_lc and spec.tool_id.lower() == query_lc:
        score += 5

    spec_tags = {tag.lower() for tag in spec.tags}
    if tokens and any(token in spec_tags for token in tokens):
        score += 3

    if tags:
        requested = {tag.lower() for tag in tags}
        if requested & spec_tags:
            score += 3

    searchable_text = f"{spec.display_name} {spec.description}".lower()
    for token in tokens:
        if token in searchable_text:
            score += 1

    return score



def search_tool_catalog(
    query: str,
    tags: list[str] | None = None,
    top_k: int = 10,
    source: str | None = None,
    category: str | None = None,
    implementation_mode: str | None = None,
) -> list[dict[str, Any]]:
    """Search metadata with deterministic relevance scoring and tie-breaking."""
    if top_k < 1:
        raise ValueError("top_k must be >= 1")

    ranked: list[tuple[int, str, dict[str, Any]]] = []
    for tool_id, spec in CATALOG.items():
        if not _passes_filters(spec, source, category, implementation_mode, tags):
            continue

        score = _score_spec(spec, query, tags)
        if score > 0 or not query.strip():
            payload = asdict(spec)
            payload["score"] = score
            ranked.append((score, tool_id, payload))

    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [payload for _, _, payload in ranked[:top_k]]



def get_tool_spec(tool_id: str) -> dict[str, Any]:
    """Return metadata spec as a plain dictionary for one tool."""
    if tool_id not in CATALOG:
        raise KeyError(f"Unknown tool_id '{tool_id}'")
    return asdict(CATALOG[tool_id])



def resolve_dependencies(tool_ids: list[str]) -> list[str]:
    """Expand dependencies in deterministic dependency-first order."""
    ordered: list[str] = []
    state: dict[str, str] = {}

    def visit(tool_id: str) -> None:
        if tool_id not in CATALOG:
            raise KeyError(f"Unknown tool_id '{tool_id}'")

        status = state.get(tool_id)
        if status == "visiting":
            raise ValueError(f"Dependency cycle detected at tool '{tool_id}'")
        if status == "done":
            return

        state[tool_id] = "visiting"
        for dependency in CATALOG[tool_id].depends_on:
            visit(dependency)
        state[tool_id] = "done"
        if tool_id not in ordered:
            ordered.append(tool_id)

    seen_inputs: set[str] = set()
    deduped_inputs: list[str] = []
    for tool_id in tool_ids:
        if tool_id not in seen_inputs:
            deduped_inputs.append(tool_id)
            seen_inputs.add(tool_id)

    for tool_id in deduped_inputs:
        visit(tool_id)

    return ordered



def load_tool_subset(tool_ids: list[str], limit: int = DEFAULT_SUBSET_LIMIT) -> list[Any]:
    """Resolve dependencies, enforce limits, and return callables in load order."""
    if limit < 1:
        raise ValueError("limit must be >= 1")
    if limit > HARD_SUBSET_LIMIT:
        raise ValueError(
            f"Requested limit {limit} exceeds hard max {HARD_SUBSET_LIMIT}"
        )

    resolved = resolve_dependencies(tool_ids)
    if len(resolved) > limit:
        raise ValueError(
            f"Resolved tool subset has {len(resolved)} tools, exceeds limit {limit}"
        )

    from src.tools.registry import get_tool_callable

    return [get_tool_callable(tool_id) for tool_id in resolved]
