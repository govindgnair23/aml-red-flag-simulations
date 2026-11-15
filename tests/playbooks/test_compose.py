"""Composable playbooks: loading, merging, versions and per-role isolation (Unit 3)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from langchain_core.messages import AIMessage
from stage_a.fakes import ScriptedModel, write

from redflag_sim import playbooks
from redflag_sim.cards import Card, CardError, load_card
from redflag_sim.cards.schema import Phase
from redflag_sim.intake import author_card
from redflag_sim.intake.author import author_message
from redflag_sim.intake.extract import Statement
from redflag_sim.intake.routing import Routing, Tag
from redflag_sim.playbooks import ROLES, PlaybookError, compose, load, version
from redflag_sim.stage_a.authors import (
    Failure,
    detector_author_message,
    example_author_message,
)
from redflag_sim.world.export import COLUMNS

REPO = Path(__file__).resolve().parents[2]
GOLDEN = REPO / "tests" / "fixtures" / "playbooks" / "legacy_messages.json"


def _playbook(root: Path, tag: str, *, timeframe, questions, display="table") -> None:
    directory = root / tag
    directory.mkdir(parents=True)
    (directory / "playbook.yaml").write_text(yaml.safe_dump({
        "tag": tag, "tables": ["transactions"], "fields": ["transactions.amount"],
        "timeframe": [{"phase": n, "weeks": w} for n, w in timeframe],
        "questions": [{"key": k, "text": t} for k, t in questions], "display": display,
    }), encoding="utf-8")
    for role in ROLES:
        (directory / f"{role}.md").write_text(f"MARK-{tag}-{role}", encoding="utf-8")


@pytest.fixture
def fixture_root(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "playbooks"
    _playbook(root, "1A", timeframe=[("window", 4)], questions=[("amount_band", "How large are the amounts?")])
    _playbook(root, "2A", timeframe=[("baseline", 12), ("window", 4)], display="before_after",
              questions=[("who", "Who is the customer?"), ("amount_band", "Duplicate wording, dropped.")])
    _playbook(root, "5A", timeframe=[("baseline", 26), ("window", 2)], display="before_after",
              questions=[("change", "How big is the change?")])
    monkeypatch.setattr(playbooks, "ROOT", root)
    return root


def test_shipped_1a_playbook() -> None:
    pset = compose(["1A"])

    assert pset.tags == ("1A",) and pset.displays == ("table",) and pset.timeframe == (("window", 4),)
    assert pset.questions == ()
    for role in ROLES:
        text = getattr(pset, f"{role}_guidance")()
        assert text.startswith(playbooks.HEADING) and len(text) > len(playbooks.HEADING) + 40, role
    for ref in pset.fields:
        table, _, column = ref.partition(".")
        assert column in COLUMNS[table], ref
    assert pset.versions == {"1A": version(playbooks.ROOT / "1A")}


def test_compose_merges_questions_timeframe_and_displays(fixture_root: Path) -> None:
    pset = compose(["2A", "5A"])

    assert pset.timeframe == (("baseline", 26), ("window", 4))
    assert [q.key for q in pset.questions] == ["who", "amount_band", "change"]
    assert pset.displays == ("before_after",)
    mixed = compose(["1A", "2A"])
    assert mixed.displays == ("table", "before_after")
    assert [q.key for q in mixed.questions] == ["amount_band", "who"]
    assert mixed.questions[0].text == "How large are the amounts?"


def test_tags_without_playbooks_are_skipped(fixture_root: Path) -> None:
    pset = compose(["3B", "1A", "8", "1A"])
    assert pset.tags == ("1A",)
    assert compose([]).detector_author_guidance() == ""


def test_any_file_change_changes_the_version(fixture_root: Path) -> None:
    before = version(fixture_root / "2A")
    (fixture_root / "2A" / "generator.md").write_text("MARK-2A-generator, edited", encoding="utf-8")
    edited = version(fixture_root / "2A")
    (fixture_root / "2A" / "notes.txt").write_text("new file", encoding="utf-8")

    assert len({before, edited, version(fixture_root / "2A")}) == 3
    assert load("2A").version == version(fixture_root / "2A")


def test_malformed_playbooks_are_refused(tmp_path: Path) -> None:
    (tmp_path / "1A").mkdir()
    (tmp_path / "1A" / "playbook.yaml").write_text("tag: 2A\n", encoding="utf-8")
    with pytest.raises(PlaybookError, match="tag"):
        load("1A", tmp_path)
    (tmp_path / "1A" / "playbook.yaml").write_text("tag: 1A\ndisplay: hologram\n", encoding="utf-8")
    with pytest.raises(PlaybookError, match="display"):
        load("1A", tmp_path)


# ---------------------------------------------------------------- isolation (R56)
def _tagged(*tags: str) -> Card:
    return replace(load_card(REPO / "cards" / "rf_cash_structuring"), tags=tags)


def _markers(text: str) -> set[str]:
    return {f"MARK-{t}-{r}" for t in ("1A", "2A", "5A") for r in ROLES if f"MARK-{t}-{r}" in text}


def test_each_role_gets_only_its_own_fragments(fixture_root: Path) -> None:
    card = _tagged("1A", "2A")

    assert _markers(detector_author_message(card)) == {"MARK-1A-detector_author", "MARK-2A-detector_author"}
    assert _markers(detector_author_message(card, [Failure("positive", "fire", "silent")])) == {
        "MARK-1A-detector_author", "MARK-2A-detector_author"}
    assert _markers(example_author_message(card)) == {"MARK-1A-example_author", "MARK-2A-example_author"}
    pset = compose(card.tags)
    assert _markers(author_message(Statement("s", "t", "c"), "doc", guidance=pset.card_author_guidance())) == {
        "MARK-1A-card_author", "MARK-2A-card_author"}
    assert _markers(pset.generator_guidance()) == {"MARK-1A-generator", "MARK-2A-generator"}


def test_legacy_cards_produce_identical_messages() -> None:
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    current = {}
    for card_id in ("rf_cash_structuring", "rf_funnel_account"):
        card = load_card(REPO / "cards" / card_id)
        assert not card.tags, f"{card_id} is tagged now; regenerate the golden messages deliberately"
        current[f"{card_id}/example"] = example_author_message(card)
        current[f"{card_id}/example_feedback"] = example_author_message(card, ["positive did not fire"])
        current[f"{card_id}/detector"] = detector_author_message(card)
        current[f"{card_id}/detector_failures"] = detector_author_message(
            card, [Failure("positive", "fire", "silent")], ["no evidence cited"])
    statement = Statement("s1", "Cash deposits just below $10,000.", "page 3")
    current["intake/author"] = author_message(statement, "FFIEC Manual.pdf")
    current["intake/author_errors_note"] = author_message(statement, "FFIEC Manual.pdf", ["card.yaml missing"],
                                                          "Draft it.")
    assert current == golden


# ---------------------------------------------------------------- cards record their routing
def test_card_round_trips_tags_playbooks_and_timeframe() -> None:
    card = replace(_tagged("1A", "5A"), playbooks={"1A": "abc123"}, timeframe=(Phase("window", 4),))
    again = Card.from_dict(card.to_dict())

    assert (again.tags, again.playbooks, again.timeframe) == (("1A", "5A"), {"1A": "abc123"}, (Phase("window", 4),))
    legacy = load_card(REPO / "cards" / "rf_cash_structuring").to_dict()
    assert not {"tags", "playbooks", "timeframe"} & legacy.keys()


@pytest.mark.parametrize("extra, problem", [
    ({"tags": ["9Z"]}, "tags"),
    ({"playbooks": {"1A": ""}}, "playbooks"),
    ({"timeframe": [{"phase": "window", "weeks": 0}]}, "timeframe"),
])
def test_bad_routing_fields_are_card_errors(extra, problem) -> None:
    data = load_card(REPO / "cards" / "rf_cash_structuring").to_dict() | extra
    with pytest.raises(CardError, match=problem):
        Card.from_dict(data)


class _Router:
    label = "fixed"

    def route(self, statement, document, workspace):
        return Routing([Tag("1A", 0.9), Tag("2A", 0.4), Tag("8", 0.2)], "Visible in the amounts.", "fixed")


def test_drafting_stamps_tags_and_sends_card_author_fragments(fixture_root: Path, tmp_path: Path) -> None:
    card = yaml.safe_load((REPO / "cards" / "rf_cash_structuring" / "card.yaml").read_text(encoding="utf-8"))
    model = ScriptedModel(replies=[
        write("/triage.json", '{"class": "transactions", "reason": "Visible."}', "t"),
        write("/card.yaml", yaml.safe_dump(card, sort_keys=False), "c"),
        AIMessage(content="done"),
    ])

    item = author_card(Statement("s1", "Cash just under $10,000.", "p. 1"), model, tmp_path / "w",
                       document="Doc", router=_Router())

    assert item.card.tags == ("1A", "2A", "8")
    assert item.card.playbooks == {"1A": version(fixture_root / "1A"), "2A": version(fixture_root / "2A")}
    assert item.card.timeframe == (Phase("window", 4), Phase("baseline", 12))
    assert _markers(model.seen_text()) == {"MARK-1A-card_author", "MARK-2A-card_author"}


def test_hidden_files_do_not_change_the_version(fixture_root: Path) -> None:
    before = version(fixture_root / "2A")
    (fixture_root / "2A" / ".DS_Store").write_bytes(b"\x00\x01finder")
    assert version(fixture_root / "2A") == before
