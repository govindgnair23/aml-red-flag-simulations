"""FallbackRouter: the typed-decision router first, the model router when it cannot answer (Unit 2)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from stage_a.fakes import ScriptedModel

from redflag_sim.intake.extract import Statement
from redflag_sim.intake.jev import JevRouter
from redflag_sim.intake.routing import (
    FallbackRouter,
    ModelRouter,
    Routing,
    RoutingError,
    Tag,
)

from .test_jev import FakeTransport, _answers

STATEMENT = Statement("s1", "Cash deposits just below the reporting threshold.", "p. 2")
MODEL_REPLY = AIMessage(content='{"primary": {"tag": "1A", "p": 0.9}, "secondary": [], '
                                '"reason": "The amounts are visible."}')


def _fallback() -> ModelRouter:
    return ModelRouter(ScriptedModel(replies=[MODEL_REPLY]))


@pytest.mark.parametrize("key, response, why", [
    (None, {}, "no key"),
    ("k", TimeoutError("timed out"), "timed out"),
    ("k", TimeoutError("read timed out"), "timed out"),
    ("k", {"answers": {}}, "primary"),
    ("k", ConnectionError("refused"), "refused"),
])
def test_failures_fall_back_to_model_router_and_audit_why(tmp_path: Path, key, response, why) -> None:
    router = FallbackRouter(JevRouter(api_key=key, transport=FakeTransport(response)), _fallback())
    routing = router.route(STATEMENT, "doc", tmp_path)

    assert routing.router.startswith("model:") and routing.primary == Tag("1A", 0.9)
    assert why in routing.fallback_reason
    audit = routing.to_dict()
    assert audit["fallback"]["from"] == "jev" and why in audit["fallback"]["reason"]
    assert "k" != audit["fallback"]["reason"]


def test_success_uses_primary_and_records_model_and_probabilities(tmp_path: Path) -> None:
    router = FallbackRouter(JevRouter(api_key="k", transport=FakeTransport(_answers("1A", 0.9, {"1A": 0.95}))),
                            _fallback())
    routing = router.route(STATEMENT, "doc", tmp_path)

    audit = routing.to_dict()
    assert audit["router"] == "jev" and audit["model"] == "jev-1.14.0" and audit["primary"]["p"] == 0.95
    assert "fallback" not in audit
    assert Routing.from_dict(json.loads(json.dumps(audit))).model == "jev-1.14.0"


def test_key_never_appears_in_fallback_reason(tmp_path: Path) -> None:
    secret = "sk-jev-secret-123"

    @dataclass
    class Leaky:
        def post(self, payload, api_key):
            raise RuntimeError(f"bad header Authorization: Bearer {api_key}")

    routing = FallbackRouter(JevRouter(api_key=secret, transport=Leaky()), _fallback()).route(
        STATEMENT, "doc", tmp_path)
    assert secret not in json.dumps(routing.to_dict())


def test_model_router_audit_is_unchanged_for_legacy_records() -> None:
    routing = Routing([Tag("1A", 0.9)], "Visible.", "model:x")
    assert set(routing.to_dict()) == {"primary", "secondary", "reason", "router"}


def test_both_failing_raises_routing_error(tmp_path: Path) -> None:
    @dataclass
    class Broken:
        label: str = "broken"

        def route(self, statement, document, workspace):
            raise RoutingError("no")

    with pytest.raises(RoutingError):
        FallbackRouter(JevRouter(api_key=None, transport=FakeTransport({})), Broken()).route(
            STATEMENT, "doc", tmp_path)
