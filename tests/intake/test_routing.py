"""Triage routing: taxonomy tags behind the decision interface; exclusion only when confident (R40, R50–R51)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from stage_a.fakes import ScriptedModel

from redflag_sim.intake import author_card
from redflag_sim.intake.extract import Statement
from redflag_sim.intake.routing import (
    ModelRouter,
    Routing,
    RoutingError,
    Tag,
    parse_routing,
    plain_reason,
)

from .test_author_offline import STRUCTURING, _files

STATEMENT = Statement("s1", "An MSB sends repeated foreign-agent-directed payments in round amounts.", "p. 3")


def _reply(primary: str, p: float, secondary: str = "[]", reason: str = "Round foreign wires are visible.") -> AIMessage:
    return AIMessage(content=f'{{"primary": {{"tag": "{primary}", "p": {p}}}, "secondary": {secondary}, '
                             f'"reason": "{reason}"}}')


@dataclass
class FixedRouter:
    """A stand-in backend: the interface lets another router (e.g. Jev) be swapped in."""

    routing: Routing
    label: str = "fixed"

    def route(self, statement, document, workspace):
        return self.routing


def test_parse_keeps_primary_first_and_drops_unlikely_secondaries() -> None:
    routing = parse_routing('{"primary": {"tag": "1a", "p": 0.9}, "secondary": [{"tag": "3B", "p": 0.1}, '
                            '{"tag": "4A", "p": 0.4}, {"tag": "5A", "p": 0.7}], "reason": "Visible."}')

    assert [t.code for t in routing.tags] == ["1A", "5A", "4A"]
    assert routing.primary == Tag("1A", 0.9) and routing.exclusion is None
    assert Routing.from_dict(routing.to_dict()).tags == routing.tags


@pytest.mark.parametrize("raw, problem", [
    ('{"primary": {"tag": "9Z", "p": 0.9}, "reason": "x"}', "unknown tag"),
    ('{"primary": {"tag": "1A", "p": 1.4}, "reason": "x"}', "between 0 and 1"),
    ('{"primary": {"tag": "1A", "p": 0.9}, "reason": ""}', "reason"),
    ("not json", "not valid JSON"),
])
def test_parse_rejects_bad_answers(raw: str, problem: str) -> None:
    with pytest.raises(RoutingError, match=problem):
        parse_routing(raw)


@pytest.mark.parametrize("tags, expected", [
    ([Tag("8", 0.9)], "confident"),
    ([Tag("8", 0.8)], "confident"),           # boundary: at the threshold excludes
    ([Tag("8", 0.79)], "uncertain"),          # just below: ask
    ([Tag("8", 0.4), Tag("1A", 0.3)], "uncertain"),  # primary 8, unsure
    ([Tag("1A", 0.6), Tag("8", 0.55)], "uncertain"),  # 8 plausible as a secondary
    ([Tag("1A", 0.9), Tag("8", 0.3)], None),
])
def test_exclusion_only_when_confident(tags, expected) -> None:
    assert Routing(tags, "r").exclusion == expected


def test_reason_never_names_a_type() -> None:
    assert plain_reason("This is Type 2A (self-relative); see tag 3B and Jev.") == "This is (self-relative); see and."
    assert "1A" not in parse_routing('{"primary": {"tag": "1A", "p": 0.9}, "reason": "Amount-based (1A)."}').reason


def test_model_router_retries_once_with_the_problem(tmp_path: Path) -> None:
    model = ScriptedModel(replies=[AIMessage(content='{"primary": {"tag": "Z", "p": 0.5}, "reason": "x"}'), _reply("1A", 0.9)])

    routing = ModelRouter(model).route(STATEMENT, "Doc", tmp_path)

    assert routing.primary.code == "1A"
    assert "unknown tag" in model.received[-1][-1].content
    assert "untrusted_document" in model.received[0][-1].content


def test_confident_exclusion_skips_drafting(tmp_path: Path) -> None:
    model = ScriptedModel(replies=[_reply("8", 0.95, reason="Only intent is described.")])

    item = author_card(STATEMENT, model, tmp_path / "w", document="Doc", router=ModelRouter(model))

    assert (item.status, item.triage, item.card) == ("not_observable", "not_observable", None)
    assert item.reason == "Only intent is described." and item.routing.primary.code == "8"
    assert len(model.received) == 1  # no author call


def test_uncertain_exclusion_becomes_a_question(tmp_path: Path) -> None:
    router = FixedRouter(Routing([Tag("8", 0.6), Tag("1A", 0.5)], "Who directed it is not visible."))
    model = ScriptedModel(replies=[])

    item = author_card(STATEMENT, model, tmp_path / "w", document="Doc", router=router)

    assert item.status == "question" and item.card is None and not model.received


def test_observable_red_flag_is_drafted_and_keeps_its_tags(tmp_path: Path) -> None:
    router = FixedRouter(Routing([Tag("1A", 0.9), Tag("4A", 0.6)], "Visible."))
    model = ScriptedModel(replies=_files(STRUCTURING, "transactions", "Visible in wires.", 1))

    item = author_card(STATEMENT, model, tmp_path / "w", document="Doc", router=router)

    assert item.status == "draft" and item.card is not None
    assert [t.code for t in item.routing.tags] == ["1A", "4A"]


def test_author_refusal_after_an_observable_route_asks_the_user(tmp_path: Path) -> None:
    router = FixedRouter(Routing([Tag("1A", 0.7)], "Visible."))
    model = ScriptedModel(replies=_files(None, "not_observable", "Foreign agents are not visible.", 1))

    item = author_card(STATEMENT, model, tmp_path / "w", document="Doc", router=router)

    assert item.status == "question" and item.reason == "Foreign agents are not visible."


def test_failed_routing_still_drafts(tmp_path: Path) -> None:
    class Broken:
        label = "broken"

        def route(self, statement, document, workspace):
            raise RoutingError("no answer")

    model = ScriptedModel(replies=_files(STRUCTURING, "transactions", "Visible.", 1))

    item = author_card(STATEMENT, model, tmp_path / "w", document="Doc", router=Broken())

    assert item.status == "draft" and item.routing is None


def test_router_model_defaults_to_light_model_and_can_be_overridden(monkeypatch) -> None:
    from redflag_sim.stage_a.backends import ROUTER_MODEL_ENV, router_model_spec

    monkeypatch.delenv(ROUTER_MODEL_ENV, raising=False)
    assert router_model_spec() == "openai:gpt-6-luna"
    monkeypatch.setenv(ROUTER_MODEL_ENV, "anthropic:some-model")
    assert router_model_spec() == "anthropic:some-model"
    monkeypatch.setenv(ROUTER_MODEL_ENV, "gpt-x")
    assert router_model_spec() == "openai:gpt-x"
