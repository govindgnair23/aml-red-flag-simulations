"""Offline author tests: fake model; check what each author receives, not model quality."""

from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from redflag_sim.cards import load_card
from redflag_sim.stage_a.authors import (
    Failure,
    author_detector,
    author_examples,
    detector_author_message,
)

from .fakes import ScriptedModel, call, write

REPO = Path(__file__).resolve().parents[2]
CARD = load_card(REPO / "cards" / "rf_cash_structuring")
MARKER = "EXAMPLE_SECRET_MARKER_7731"

DETECTOR_SQL = """
SELECT [a.customer_id] AS customer_ids, [a.account_id] AS account_ids, [t.txn_id] AS txn_ids,
       t.ts AS window_start, t.ts AS window_end, 'big cash' AS explanation
FROM transactions t JOIN accounts a USING (account_id)
WHERE t.code = 'CASH_DEPOSIT' AND t.amount >= 8000 AND t.amount < 10000
"""

OVERDRAWING_EXAMPLE = f'''
"""{MARKER}"""
from redflag_sim.world import World, Fixed
from redflag_sim.world.rules import Payments

EXPECTED = "fire"
BREAKS = None
DESCRIPTION = "overdraws on purpose"


def build():
    world = World(seed=1)
    c = world.add_customer(occupation="nurse", onboarded="2025-01-01")
    world.open_account(c, opened="2025-01-01", opening_balance=10)
    world.intervene(c, window=("2025-02-03", "2025-02-04"),
                    rule=Payments(name="wires", code="WIRE_OUT", count=1, amount=Fixed(5000)))
    return world
'''


def _card_dir_with_examples(tmp_path: Path) -> Path:
    card_dir = tmp_path / "cards" / CARD.id
    (card_dir / "examples").mkdir(parents=True)
    (card_dir / "examples" / "positive.py").write_text(f"# {MARKER}\n")
    return card_dir


def test_detector_author_never_receives_example_contents(tmp_path: Path) -> None:
    _card_dir_with_examples(tmp_path)
    model = ScriptedModel(replies=[
        write("/detector.sql", DETECTOR_SQL, "w1"),
        call("check_detector", {}, "c1"),
        AIMessage(content="c1..c4 implemented"),
    ])
    failures = [Failure("near_miss_c4", "silent", "fired", "c4", CARD.condition("c4").text)]

    detector = author_detector(CARD, tmp_path / "work" / "detector", model, failures=failures)

    assert detector.name == "detector.sql"
    seen = model.seen_text()
    assert MARKER not in seen
    assert "near_miss_c4" in seen
    assert "breaks c4" in seen
    visible = {p.name for p in (tmp_path / "work" / "detector").iterdir() if not p.name.startswith(".")}
    assert visible == {"card.yaml", "detector.sql"}


def test_detector_author_check_tool_runs_in_sandbox(tmp_path: Path) -> None:
    model = ScriptedModel(replies=[
        write("/detector.sql", "SELEC broken", "w1"),
        call("check_detector", {}, "c1"),
        AIMessage(content="done"),
    ])

    author_detector(CARD, tmp_path / "detector", model)

    tool_results = [m for batch in model.received for m in batch if isinstance(m, ToolMessage)]
    assert any("ERROR running detector.sql" in str(m.content) for m in tool_results)


def test_detector_message_lists_failures_without_data() -> None:
    message = detector_author_message(
        CARD, [Failure("positive", "fire", "silent", detail="0 hits")]
    )

    assert "positive example where every condition holds" in message
    assert "expected fire, got silent" in message


def test_invariant_breaking_example_is_reported_to_example_author(tmp_path: Path) -> None:
    model = ScriptedModel(replies=[
        write("/examples/positive.py", OVERDRAWING_EXAMPLE, "w1"),
        call("run_example", {"name": "positive"}, "r1"),
        AIMessage(content="done"),
    ])

    result = author_examples(CARD, tmp_path / "examples_ws", model)

    tool_results = [str(m.content) for batch in model.received for m in batch if isinstance(m, ToolMessage)]
    assert any("ERROR in positive.py" in r and "overdraft" in r for r in tool_results)
    assert any("positive.py failed to run" in p and "overdraft" in p for p in result.problems)
    assert any("near_miss_c1.py is missing" in p for p in result.problems)


def test_example_author_receives_card_but_no_detector(tmp_path: Path) -> None:
    card_dir = _card_dir_with_examples(tmp_path)
    (card_dir / "detector.sql").write_text(f"-- {MARKER}\nSELECT 1")
    model = ScriptedModel(replies=[AIMessage(content="nothing to do")])

    author_examples(CARD, tmp_path / "examples_ws", model, feedback=["near_miss_c2.py is missing"])

    seen = model.seen_text()
    assert MARKER not in seen
    assert "rf_cash_structuring" in seen
    assert "near_miss_c2.py is missing" in seen
    assert "world.intervene" in seen  # the world API reference is in the system prompt
    files = {p.relative_to(tmp_path / "examples_ws").as_posix() for p in (tmp_path / "examples_ws").rglob("*") if p.is_file()}
    assert files == {"card.yaml"}


def test_openai_model_requires_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from redflag_sim.stage_a.backends import BackendError, make_chat_model

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(BackendError, match="OPENAI_API_KEY"):
        make_chat_model("openai:gpt-6.1-sol")


def test_openai_model_uses_responses_api_and_env_model(monkeypatch: pytest.MonkeyPatch) -> None:
    from redflag_sim.stage_a.backends import make_chat_model

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("REDFLAG_SIM_MODEL", "some-model")  # a bare name means OpenAI
    model = make_chat_model()

    assert model.model_name == "some-model"
    assert model.use_responses_api is True


def test_other_providers_are_built_from_provider_model_specs(monkeypatch: pytest.MonkeyPatch) -> None:
    from redflag_sim.stage_a.backends import make_backend

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-real")
    monkeypatch.setenv("REDFLAG_SIM_MODEL", "anthropic:claude-test")
    monkeypatch.delenv("REDFLAG_SIM_BACKEND", raising=False)
    backend = make_backend()

    assert type(backend.model).__name__ == "ChatAnthropic"
    assert backend.label == "deepagents:anthropic:claude-test"


def test_google_model_requests_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    from redflag_sim.stage_a.backends import (
        MODEL_MAX_RETRIES,
        MODEL_TIMEOUT_S,
        make_chat_model,
    )

    pytest.importorskip("langchain_google_genai")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-real")
    model = make_chat_model("google_genai:gemini-test")

    assert model.timeout == MODEL_TIMEOUT_S
    assert model.max_retries == MODEL_MAX_RETRIES


def test_missing_provider_package_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.util

    from redflag_sim.stage_a.backends import BackendError, make_chat_model

    if importlib.util.find_spec("langchain_ollama") is not None:
        pytest.skip("langchain-ollama is installed")
    with pytest.raises(BackendError, match="provider package"):
        make_chat_model("ollama:llama-test")


def test_example_message_lists_conditions_allowed_to_fail() -> None:
    from dataclasses import replace

    from redflag_sim.stage_a.authors import example_author_message

    c1, c2, c3, c4 = (replace(c, depends_on=()) for c in CARD.conditions)
    card = replace(CARD, conditions=(c1, c2, replace(c3, depends_on=("c1", "c2")), c4))
    message = example_author_message(card)

    assert "- near_miss_c1: break c1; c3 may also fail because they depend on c1; keep c2, c4 true" in message
    assert "- near_miss_c3: break c3; keep c1, c2, c4 true" in message


# ------------------------------------------------------------ institution profile (R76)
def _unusual_profile_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from redflag_sim.institution_runtime import INSTITUTION_ENV
    from redflag_sim.world.institution import Profile, save_profile

    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c != "WIRE_OUT"]
    data["limits"]["P2P_OUT"] = {"individual": {"daily": 1234}}
    data["teller_hours"] = {"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "open": 9, "close": 16}
    profile = Profile.from_dict(data)
    path = tmp_path / "institution.yaml"
    save_profile(profile, path)
    monkeypatch.setenv(INSTITUTION_ENV, str(path))
    return profile


def _profile_lines(profile) -> list[str]:
    from redflag_sim.world.institution import prompt_text

    return [line for line in prompt_text(profile).splitlines() if line.strip()]


def test_example_author_sees_the_institution_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    profile = _unusual_profile_env(tmp_path, monkeypatch)
    model = ScriptedModel(replies=[AIMessage(content="nothing to do")])

    author_examples(CARD, tmp_path / "examples_ws", model)

    seen = model.seen_text()
    assert "{institution}" not in seen
    for line in _profile_lines(profile):
        assert line in seen
    assert "$1,000 per calendar day" not in seen  # the old hard-coded rule is gone


def test_detector_author_never_sees_the_institution_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    profile = _unusual_profile_env(tmp_path, monkeypatch)
    model = ScriptedModel(replies=[write("/detector.sql", DETECTOR_SQL, "w1"), AIMessage(content="done")])

    author_detector(CARD, tmp_path / "work" / "detector", model)

    seen = model.seen_text()
    for line in _profile_lines(profile):
        assert line not in seen
    assert "1,234" not in seen and "teller hours" not in seen.lower()
