"""The opt-in typed-decision router (Unit 2): questions out, answers mapped onto ``Routing``.

Offline only: a fake transport stands in for the service.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from redflag_sim.intake.extract import Statement
from redflag_sim.intake.jev import (
    DEFAULT_MODEL,
    JevError,
    JevRouter,
    build_request,
    load_tag_questions,
    to_routing,
)
from redflag_sim.intake.routing import FIXED_REASONS, TAGS

STATEMENT = Statement("s1", "A customer deposits cash just below $10,000 on several days.", "page 4, Cash")
DOCUMENT = "Internal Bank Memo for Acme Credit Union.pdf"


def _answers(choice: str, choice_p: float, nouls: dict[str, float]) -> dict[str, Any]:
    probs = {t: (choice_p if t == choice else (1 - choice_p) / (len(TAGS) - 1)) for t in TAGS}
    answers: dict[str, Any] = {"primary": {"type": "choice", "choice": choice, "confidence": choice_p,
                                           "probabilities": probs}}
    for tag in TAGS:
        answers[f"tag_{tag}"] = {"type": "noul", "noul": nouls.get(tag, 0.01)}
    return {"model": "jev-1.14.0", "answers": answers, "usage": {"input_tokens": 300, "output_tokens": 20}}


@dataclass
class FakeTransport:
    response: dict[str, Any] | Exception
    calls: list[tuple[dict[str, Any], str]] = field(default_factory=list)

    def post(self, payload: dict[str, Any], api_key: str) -> dict[str, Any]:
        self.calls.append((payload, api_key))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


@dataclass
class FakeReasoner:
    text: str = "Most of this shows up in deposits, but whether it can be seen at all is unclear (type 2A, Jev)."
    calls: list[Any] = field(default_factory=list)

    def explain(self, statement, routing, workspace) -> str:
        self.calls.append((statement, routing))
        return self.text


def _router(response, reasoner=None, key: str | None = "test-key") -> tuple[JevRouter, FakeTransport]:
    transport = FakeTransport(response)
    return JevRouter(api_key=key, transport=transport, reasoner=reasoner), transport


def test_questions_cover_every_tag_in_plain_words() -> None:
    questions = load_tag_questions()
    assert set(questions) == set(TAGS)
    for tag, q in questions.items():
        assert q["option"].strip() and q["question"].strip().endswith("?"), tag


def test_request_has_one_choice_and_one_yes_no_per_tag() -> None:
    payload = build_request(STATEMENT)

    assert payload["model"] == DEFAULT_MODEL == "jev-1.14.0"
    primary = payload["questions"]["primary"]
    assert primary["type"] == "choice" and set(primary["criteria"]) == set(TAGS)
    assert {k for k in payload["questions"] if k != "primary"} == {f"tag_{t}" for t in TAGS}
    assert all(payload["questions"][f"tag_{t}"]["type"] == "noul" for t in TAGS)


def test_payload_contains_only_the_statement_and_citation(tmp_path: Path) -> None:
    router, transport = _router(_answers("1A", 0.9, {"1A": 0.95}))
    router.route(STATEMENT, DOCUMENT, tmp_path)

    payload, key = transport.calls[0]
    assert key == "test-key"
    assert payload["state"] == {"red_flag": STATEMENT.text, "citation": STATEMENT.citation}
    assert set(payload) == {"model", "state", "questions"}
    assert "Acme" not in json.dumps(payload)


def test_confident_route_maps_primary_and_secondaries(tmp_path: Path) -> None:
    reasoner = FakeReasoner()
    router, _ = _router(_answers("2A", 0.8, {"2A": 0.85, "5A": 0.4, "8": 0.05}), reasoner)
    routing = router.route(STATEMENT, DOCUMENT, tmp_path)

    assert [(t.code, t.probability) for t in routing.tags] == [("2A", 0.85), ("5A", 0.4)]
    assert routing.exclusion is None
    assert routing.reason == FIXED_REASONS["2A"] and not reasoner.calls
    assert routing.router == "jev" and routing.model == "jev-1.14.0"


def test_plausible_not_observable_asks_with_a_model_written_plain_reason(tmp_path: Path) -> None:
    reasoner = FakeReasoner()
    router, _ = _router(_answers("1A", 0.7, {"1A": 0.75, "8": 0.6}), reasoner)
    routing = router.route(STATEMENT, DOCUMENT, tmp_path)

    assert routing.primary.code == "1A" and routing.exclusion == "uncertain"
    assert len(reasoner.calls) == 1
    assert "2A" not in routing.reason and "jev" not in routing.reason.lower() and "type" not in routing.reason


def test_low_top_probability_also_gets_a_model_written_reason(tmp_path: Path) -> None:
    reasoner = FakeReasoner("The amounts can be seen, the purpose cannot.")
    router, _ = _router(_answers("3B", 0.45, {"3B": 0.5, "1D": 0.3}), reasoner)
    routing = router.route(STATEMENT, DOCUMENT, tmp_path)

    assert routing.reason == "The amounts can be seen, the purpose cannot." and reasoner.calls


def test_uncertain_route_without_reasoner_falls_back_to_fixed_reason(tmp_path: Path) -> None:
    router, _ = _router(_answers("3B", 0.45, {"3B": 0.5}))
    assert router.route(STATEMENT, DOCUMENT, tmp_path).reason == FIXED_REASONS["3B"]


def test_confident_not_observable_is_excluded_with_fixed_reason(tmp_path: Path) -> None:
    router, _ = _router(_answers("8", 0.9, {"8": 0.9}))
    routing = router.route(STATEMENT, DOCUMENT, tmp_path)

    assert routing.primary.code == "8" and routing.exclusion == "confident"
    assert routing.reason == FIXED_REASONS["8"]


def test_missing_key_raises_without_calling(tmp_path: Path) -> None:
    router, transport = _router(_answers("1A", 0.9, {}), key=None)
    with pytest.raises(JevError, match="no key"):
        router.route(STATEMENT, DOCUMENT, tmp_path)
    assert not transport.calls


@pytest.mark.parametrize("response", [
    {"answers": {}},
    {"answers": {"primary": {"type": "choice", "choice": "9Z", "probabilities": {}}}},
    {"model": "jev-1.14.0", "answers": {**_answers("1A", 0.9, {})["answers"],
                                        "tag_1A": {"type": "noul", "noul": 1.7}}},
    {"model": "jev-1.14.0", "answers": {k: v for k, v in _answers("1A", 0.9, {})["answers"].items()
                                        if k != "tag_5B"}},
    "not a dict",
])
def test_malformed_answers_raise(response) -> None:
    with pytest.raises(JevError):
        to_routing(response)


def test_reasons_never_name_tags_or_the_service() -> None:
    for tag, reason in FIXED_REASONS.items():
        assert tag not in reason.split() and "jev" not in reason.lower() and "type" not in reason.lower(), tag


@pytest.mark.parametrize("nouls", [
    {"1A": 0.05, "3A": 0.9},   # the primary's own yes/no answer says no
    {"1A": 0.4, "3A": 0.95},   # another type is clearly more likely than the primary
])
def test_inconsistent_answers_raise_so_the_model_router_decides(nouls) -> None:
    with pytest.raises(JevError, match="inconsistent"):
        to_routing(_answers("1A", 0.8, nouls))


def test_consistent_answers_still_map() -> None:
    routing = to_routing(_answers("1A", 0.8, {"1A": 0.7, "3A": 0.8}))
    assert routing.primary.code == "1A"


def test_plain_http_url_is_refused_before_sending_the_key() -> None:
    from redflag_sim.intake.jev import HttpTransport

    with pytest.raises(JevError, match="https"):
        HttpTransport(url="http://example.invalid/route").post({}, "secret-key")


def test_redirects_are_refused() -> None:
    import urllib.error
    import urllib.request

    from redflag_sim.intake.jev import _RefuseRedirects

    req = urllib.request.Request("https://example.invalid/a", headers={"Authorization": "Bearer k"})
    with pytest.raises(urllib.error.HTTPError):
        _RefuseRedirects().redirect_request(req, None, 302, "Found", {}, "https://elsewhere.invalid/")
