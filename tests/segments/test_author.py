"""The segment author: suggest, draft and "ask me more" with fake backends (R84, R85, R86, R92).

Fake backends write fixed JSON files and record what they receive: the system prompt, the
message and every file in their workspace when they run. No live model calls.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Sequence
from pathlib import Path

import pytest
import yaml

from redflag_sim.app import jobs
from redflag_sim.app.service import AppError, Service
from redflag_sim.app.store import AppPaths, now
from redflag_sim.segments.author import (
    Question,
    SegmentAuthorError,
    Suggestion,
    draft,
    draft_template,
    questions_for,
    suggest_segments,
)
from redflag_sim.segments.builtin import BUILTIN
from redflag_sim.segments.template import SegmentTemplate, validate_template
from redflag_sim.world.institution import Profile

REPO = Path(__file__).resolve().parents[2]
TOKEN, PORT = "launch-token-for-tests", 8765
HEADERS = {"Host": f"127.0.0.1:{PORT}", "Origin": f"http://127.0.0.1:{PORT}"}
ABOUT = {"revision": 1, "kind": "community", "lines": ["retail", "small business"]}
STALE = "card.yaml"

#: A valid business template the fake author writes (with some cash, so it can hold cash deposits).
SHOPS = {
    "customer_type": "business",
    "industries": ["Grocery and Convenience Retailers", "Specialty Food Retailers"],
    "settings": {
        "monthly_revenue": {"low": 20000, "high": 60000},
        "cash_share_of_receipts": {"low": 0.2, "high": 0.4},
        "card_share_of_receipts": {"low": 0.55, "high": 0.8},
        "check_share_of_receipts": {"low": 0.0, "high": 0.05},
        "employees": {"low": 1, "high": 3},
        "regular_suppliers": {"low": 2, "high": 5},
        "foreign_supplier_share": {"low": 0.0, "high": 0.0},
        "rent": {"low": 1500, "high": 4000},
        "seasonality": ["none"],
        "years_trading": {"low": 1, "high": 15},
    },
}


def _with(**changes) -> dict:
    data = json.loads(json.dumps(SHOPS))
    for key, value in changes.items():
        if key in data:
            data[key] = value
        else:
            data["settings"][key] = value
    return data


class FakeAuthor:
    """Writes one fixed set of files per turn (the last set repeats) and records what it receives."""

    label = "fake"

    def __init__(self, turns: Sequence[dict[str, object]], plant: dict[str, str] | None = None) -> None:
        self.turns = list(turns)
        self.plant = plant or {}
        self.calls: list[dict[str, object]] = []

    def run(self, *, system_prompt: str, message: str, workspace: Path, tools: Sequence[str]) -> str:
        files = {str(p.relative_to(workspace)): p.read_text(encoding="utf-8")
                 for p in sorted(workspace.rglob("*")) if p.is_file()}
        self.calls.append({"system_prompt": system_prompt, "message": message, "files": files,
                           "workspace": workspace, "tools": list(tools)})
        turn = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
        for name, content in turn.items():
            (workspace / name).write_text(content if isinstance(content, str) else json.dumps(content))
        for name, content in self.plant.items():  # a stale file left behind for the next turn
            (workspace / name).write_text(content)
        return "done"

    def seen(self) -> str:
        return "\n".join(f"{c['system_prompt']}\n{c['message']}\n" + "\n".join(c["files"].values())
                         for c in self.calls)


def _plant(workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / STALE).write_text((REPO / "cards" / "rf_cash_structuring" / "card.yaml").read_text())


def _draft(author, workspace, **kw) -> SegmentTemplate:
    return draft_template("Corner shops", "Small local shops that take some cash", ABOUT, Profile.default(),
                          kw.pop("planned_kinds", frozenset()), author, workspace, **kw)


# ------------------------------------------------------------------ the author alone
def test_each_turn_gets_a_fresh_workspace(tmp_path):
    workspace = tmp_path / "ws"
    _plant(workspace)
    author = FakeAuthor([{"template.json": _with(rent={"low": 5, "high": 1})}, {"template.json": SHOPS}],
                        plant={STALE: "stale"})
    template = _draft(author, workspace)
    assert template.industries == ("Grocery and Convenience Retailers", "Specialty Food Retailers")
    assert len(author.calls) == 2  # a draft and a repair
    for call in author.calls:
        assert STALE not in call["files"]

    _plant(workspace)
    asker = FakeAuthor([{"questions.json": {"questions": [
        {"setting": "cash_share_of_receipts", "text": "About how much of their takings is cash?"}]}}])
    questions = questions_for(template, ABOUT, asker, workspace)
    assert questions == [Question("cash_share_of_receipts", "About how much of their takings is cash?")]
    assert STALE not in asker.calls[0]["files"]

    _plant(workspace)
    suggester = FakeAuthor([{"suggestions.json": {"suggestions": [
        {"name": f"Segment {i}", "description": "Who they are.", "expressible": True, "reason": ""}
        for i in range(3)]}}])
    suggest_segments(ABOUT, Profile.default(), suggester, workspace)
    assert STALE not in suggester.calls[0]["files"]


def test_a_role_phrase_in_an_industry_is_refused(tmp_path):
    author = FakeAuthor([{"template.json": _with(industries=["structuring front business"])}])
    with pytest.raises(SegmentAuthorError, match="industry"):
        _draft(author, tmp_path / "ws")
    assert len(author.calls) == 3  # the draft and two repairs
    for call in author.calls[1:]:
        assert "not a known industry" in call["message"]


def test_the_draft_prompt_renders_the_vocabulary_and_its_rule(tmp_path):
    author = FakeAuthor([{"template.json": SHOPS}])
    template = _draft(author, tmp_path / "ws")
    prompt = author.calls[0]["system_prompt"]
    assert "Share of receipts paid in cash" in prompt and "% of gross receipts by value" in prompt
    assert "you may only use these settings" in prompt.lower()
    assert "Grocery and Convenience Retailers" in prompt and "nurse" in prompt
    # NAICS titles hold commas, so each industry is a line of its own, quoted as written
    assert '\n- "Greenhouse, Nursery, and Floriculture Production"\n' in prompt
    # code sets who the segment is; the model only fills in the settings
    assert (template.segment_id, template.name) == ("corner_shops", "Corner shops")
    assert author.calls[0]["tools"] == []


def test_planned_kinds_are_kept_by_code(tmp_path):
    author = FakeAuthor([{"template.json": {**SHOPS, "planned_kinds": []}}])
    template = _draft(author, tmp_path / "ws", planned_kinds=frozenset({"CASH_DEPOSIT"}))
    assert template.planned_kinds == {"CASH_DEPOSIT"}
    assert "cash deposits" in author.calls[0]["message"]


def test_a_planned_kind_the_draft_lacks_is_repaired(tmp_path):
    no_cash = _with(cash_share_of_receipts={"low": 0, "high": 0}, card_share_of_receipts={"low": 0.9, "high": 1})
    author = FakeAuthor([{"template.json": no_cash}, {"template.json": SHOPS}])
    template = _draft(author, tmp_path / "ws", planned_kinds=frozenset({"CASH_DEPOSIT"}))
    assert "CASH_DEPOSIT" in template.kinds()
    assert "never happens" in author.calls[1]["message"]


def _base_dict(base: SegmentTemplate, **settings) -> dict:
    data = json.loads(json.dumps(base.to_dict()))
    data["settings"].update(settings)
    return data


def test_a_base_template_is_edited_and_keeps_its_identity(tmp_path):
    base = BUILTIN["small_business"]
    widened = _base_dict(base, foreign_supplier_share={"low": 0.0, "high": 0.2}, foreign_countries=["MX"])
    dropped = {**widened, "settings": {k: v for k, v in widened["settings"].items() if k != "rent"}}
    author = FakeAuthor([{"template.json": dropped}, {"template.json": widened}])
    result = draft(base.name, base.description, ABOUT, Profile.default(), frozenset({"WIRE_OUT", "FOREIGN"}),
                   author, tmp_path / "ws", base=base, added_kinds=frozenset({"WIRE_OUT", "FOREIGN"}))
    template = result.template
    assert (template.segment_id, template.name) == ("small_business", "Small business")
    assert json.loads(author.calls[0]["files"]["template.json"])["settings"]["rent"] == {"low": 1500, "high": 4500}
    assert "Monthly rent" in author.calls[1]["message"]  # a dropped setting must be kept
    assert template.planned_kinds == {"WIRE_OUT", "FOREIGN"}
    assert result.changed == ("foreign_supplier_share", "foreign_countries") and result.forced == ()


@pytest.mark.parametrize(("bad", "says"), [
    ({"monthly_revenue": {"low": 20000, "high": 25000}}, "Monthly revenue"),  # narrows a range it may not touch
    ({"cash_share_of_receipts": {"low": 0.0, "high": 0.0},
      "card_share_of_receipts": {"low": 0.85, "high": 1.0}}, "Share of receipts paid in cash"),  # zeroes cash
    ({"rent": {"low": 1000, "high": 6000}}, "Monthly rent"),  # unrelated, even widened
])
def test_a_widening_changes_only_settings_for_the_added_activity(tmp_path, bad, says):
    base = BUILTIN["small_business"]
    good = {"foreign_supplier_share": {"low": 0.0, "high": 0.2}, "foreign_countries": ["MX"]}
    author = FakeAuthor([{"template.json": _base_dict(base, **good, **bad)}, {"template.json": _base_dict(base, **good)}])
    result = draft(base.name, base.description, ABOUT, Profile.default(), frozenset({"WIRE_OUT", "FOREIGN"}),
                   author, tmp_path / "ws", base=base, added_kinds=frozenset({"WIRE_OUT", "FOREIGN"}))
    assert says in author.calls[1]["message"] and "keep" in author.calls[1]["message"]
    assert result.template.settings == BUILTIN["small_business"].settings | {
        "foreign_supplier_share": result.template.settings["foreign_supplier_share"],
        "foreign_countries": ("MX",)}


def test_a_widening_never_narrows_or_changes_industries(tmp_path):
    base = BUILTIN["small_business"]
    narrowed = _base_dict(base, foreign_supplier_share={"low": 0.0, "high": 0.2}, foreign_countries=["MX"],
                          regular_suppliers={"low": 2, "high": 3})  # makes the added kind, but narrows
    narrowed["industries"] = ["Restaurants and Other Eating Places"]
    author = FakeAuthor([{"template.json": narrowed}])
    with pytest.raises(SegmentAuthorError) as info:
        draft(base.name, base.description, ABOUT, Profile.default(), frozenset({"WIRE_OUT", "FOREIGN"}),
              author, tmp_path / "ws", base=base, added_kinds=frozenset({"WIRE_OUT", "FOREIGN", "ACH_DEBIT"}))
    assert "never narrows" in str(info.value) and "industries" in str(info.value)


def test_a_widening_may_not_add_an_unrelated_setting(tmp_path):
    data = _base_dict(BUILTIN["small_business"])
    data["settings"].pop("years_trading")
    base = SegmentTemplate.from_dict(data)
    good = {"foreign_supplier_share": {"low": 0.0, "high": 0.2}, "foreign_countries": ["MX"]}
    sneaky = {**_base_dict(base, **good)}
    sneaky["settings"]["years_trading"] = {"low": 1, "high": 5}
    author = FakeAuthor([{"template.json": sneaky}, {"template.json": _base_dict(base, **good)}])
    result = draft(base.name, base.description, ABOUT, Profile.default(), frozenset({"WIRE_OUT", "FOREIGN"}),
                   author, tmp_path / "ws", base=base, added_kinds=frozenset({"WIRE_OUT", "FOREIGN"}))
    assert "Years trading" in author.calls[1]["message"]
    assert "years_trading" not in result.template.settings


def test_a_disallowed_change_is_reported_with_validation_problems(tmp_path):
    """Not forced when the template is invalid anyway: the author hears about both in one round."""
    base = BUILTIN["small_business"]
    bad = _base_dict(base, foreign_supplier_share={"low": 0.0, "high": 0.2}, foreign_countries=["MX"],
                     rent={"low": 1000, "high": 4500}, employees={"low": 5, "high": 1})
    good = _base_dict(base, foreign_supplier_share={"low": 0.0, "high": 0.2}, foreign_countries=["MX"])
    author = FakeAuthor([{"template.json": bad}, {"template.json": good}])
    result = draft(base.name, base.description, ABOUT, Profile.default(), frozenset({"WIRE_OUT", "FOREIGN"}),
                   author, tmp_path / "ws", base=base, added_kinds=frozenset({"WIRE_OUT", "FOREIGN"}))
    repair = author.calls[1]["message"]
    assert "Monthly rent" in repair and "low value (5) is above the high value (1)" in repair
    assert result.forced == ()


def test_a_change_validation_forces_is_kept_and_noted(tmp_path):
    base = BUILTIN["retail_salaried"]
    base = SegmentTemplate.from_dict(_base_dict(base, cash_income_share={"low": 0.3, "high": 0.5},
                                                monthly_income={"low": 4000, "high": 6000}))
    # The institution now takes at most $40 a day in cash per account: up to $3,000 a month in cash
    # no longer fits, so the widening must lower the cash share although it adds only foreign wires.
    profile = Profile.default().to_dict()
    profile.setdefault("limits", {})["CASH_DEPOSIT"] = {"individual": {"daily": 40}}
    institution = Profile.from_dict(profile)
    assert validate_template(base, institution)
    widened = _base_dict(base, foreign_wires_per_year={"low": 0, "high": 3}, foreign_countries=["MX"],
                         cash_income_share={"low": 0.0, "high": 0.05})
    author = FakeAuthor([{"template.json": widened}])
    result = draft(base.name, base.description, ABOUT, institution, frozenset({"WIRE_OUT", "FOREIGN"}), author,
                   tmp_path / "ws", base=base, added_kinds=frozenset({"WIRE_IN", "WIRE_OUT", "FOREIGN"}))
    assert result.forced == ("cash_income_share",)
    assert set(result.changed) == {"cash_income_share", "foreign_wires_per_year", "foreign_countries"}


def test_an_answers_redraft_changes_only_what_was_asked(tmp_path):
    base = SegmentTemplate.from_dict({**SHOPS, "segment_id": "corner_shops", "version": 2, "name": "Corner shops",
                                      "description": "Small local shops", "planned_kinds": []})
    sneaky = _with(cash_share_of_receipts={"low": 0.3, "high": 0.4}, years_trading={"low": 3, "high": 9})
    honest = _with(cash_share_of_receipts={"low": 0.3, "high": 0.4})
    author = FakeAuthor([{"template.json": sneaky}, {"template.json": honest}])
    result = draft(base.name, base.description, ABOUT, Profile.default(), frozenset(), author, tmp_path / "ws",
                   base=base, answers={"cash_share_of_receipts": "About a third."})
    assert "Years trading" in author.calls[1]["message"] and "wasn't asked" in author.calls[1]["message"]
    assert result.changed == ("cash_share_of_receipts",)


def test_the_hint_names_only_the_draft_customer_types_settings(tmp_path):
    base = BUILTIN["small_business"]
    author = FakeAuthor([{"template.json": _base_dict(base, cash_share_of_receipts={"low": 0.05, "high": 0.15})}])
    draft(base.name, base.description, ABOUT, Profile.default(), frozenset({"CASH_DEPOSIT"}), author,
          tmp_path / "ws", base=base)
    message = author.calls[0]["message"]
    assert "Share of receipts paid in cash" in message
    assert "Share of income received in cash" not in message
    fresh = FakeAuthor([{"template.json": SHOPS}])
    _draft(fresh, tmp_path / "ws2", planned_kinds=frozenset({"CASH_DEPOSIT"}))
    assert "Share of income received in cash (individuals)" in fresh.calls[0]["message"]
    assert "Share of receipts paid in cash (businesses)" in fresh.calls[0]["message"]


def test_answers_reach_the_redraft(tmp_path):
    base = SegmentTemplate.from_dict({**SHOPS, "segment_id": "corner_shops", "version": 2, "name": "Corner shops",
                                      "description": "Small local shops", "planned_kinds": []})
    author = FakeAuthor([{"template.json": _with(cash_share_of_receipts={"low": 0.3, "high": 0.4})}])
    template = draft_template(base.name, base.description, ABOUT, Profile.default(), frozenset(), author,
                              tmp_path / "ws", base=base,
                              answers={"cash_share_of_receipts": "About a third of takings is cash."})
    message = author.calls[0]["message"]
    assert "About a third of takings is cash." in message
    assert "Share of receipts paid in cash" in message
    assert template.settings["cash_share_of_receipts"].low == 0.3


def test_an_inexpressible_suggestion_is_marked_coming_later(tmp_path):
    items = [
        {"name": "Corner shops", "description": "Local shops.", "expressible": True, "reason": ""},
        {"name": "Nurses", "description": "Salaried nurses.", "expressible": True, "reason": ""},
        {"name": "Crypto traders", "description": "People trading on exchanges.", "expressible": False,
         "reason": "Exchange transfers are not among the settings."},
    ]
    author = FakeAuthor([{"suggestions.json": {"suggestions": items}}])
    out = suggest_segments(ABOUT, Profile.default(), author, tmp_path / "ws")
    assert [s.name for s in out] == ["Corner shops", "Nurses", "Crypto traders"]
    assert out[2] == Suggestion("Crypto traders", "People trading on exchanges.", False,
                                "Exchange transfers are not among the settings.")
    assert out[2].coming_later and not out[0].coming_later
    assert "retail" in author.calls[0]["message"]


@pytest.mark.parametrize("bad", [
    [{"name": "Only one", "description": "x", "expressible": True, "reason": ""}] * 2,  # too few
    [{"name": f"S{i}", "description": "x", "expressible": True, "reason": ""} for i in range(9)],  # too many
    [{"name": f"S{i}", "description": "x", "expressible": False, "reason": ""} for i in range(3)],  # no reason
])
def test_bad_suggestions_are_repaired_then_refused(tmp_path, bad):
    author = FakeAuthor([{"suggestions.json": {"suggestions": bad}}])
    with pytest.raises(SegmentAuthorError):
        suggest_segments(ABOUT, Profile.default(), author, tmp_path / "ws")
    assert len(author.calls) == 3


def test_a_question_about_an_unknown_setting_is_repaired(tmp_path):
    template = SegmentTemplate.from_dict({**SHOPS, "segment_id": "corner_shops", "version": 1,
                                          "name": "Corner shops", "description": "x", "planned_kinds": []})
    author = FakeAuthor([
        {"questions.json": {"questions": [{"setting": "monthly_income", "text": "Income?"}]}},
        {"questions.json": {"questions": [{"setting": "rent", "text": "What rent do they pay?"}]}},
    ])
    assert questions_for(template, ABOUT, author, tmp_path / "ws") == [Question("rent", "What rent do they pay?")]
    assert "monthly_income" in author.calls[1]["message"]


# ------------------------------------------------------------------ in the app
def _service(tmp_path: Path, author: FakeAuthor) -> tuple[Service, object]:
    service = Service(AppPaths(tmp_path / "home"), token=TOKEN, port=PORT, author_factory=lambda: author)
    service.store.set_setting("institution_confirmed", True)
    session = service.open_session(TOKEN, HEADERS)
    service.save_institution_about(session, "community", ["retail", "small business"])
    return service, session


def _add_card(service: Service, flag: str, *, approved: bool) -> None:
    target = service.paths.card_dir(flag)
    shutil.copytree(REPO / "cards" / flag, target)
    version = yaml.safe_load((target / "card.yaml").read_text())["version"]
    service.store.run(
        "INSERT INTO cards(id, state, version, triage, reason, approved_version, created, updated) "
        "VALUES (?, ?, ?, 'transactions', 'test', ?, ?, ?)",
        flag, "approved" if approved else "draft", version, version if approved else None, now(), now())


def _card_texts() -> list[str]:
    """Each repo card's id, statement, condition texts and detector, as the author must never see them."""
    out = []
    for card_dir in sorted((REPO / "cards").iterdir()):
        card = yaml.safe_load((card_dir / "card.yaml").read_text())
        out += [card["id"], " ".join(card["source"]["text"].split())]
        out += [" ".join(c["text"].split()) for c in card["conditions"]]
        out += [" ".join(c["template"].split()) for c in card["conditions"] if c.get("template")]
        detector = card_dir / "detector.sql"
        if detector.is_file():
            out.append(" ".join(detector.read_text().split()))
    return out


def test_the_author_never_receives_cards_or_detectors(tmp_path):
    wires = _with(foreign_supplier_share={"low": 0.0, "high": 0.1}, foreign_countries=["MX"])
    author = FakeAuthor([{"template.json": wires}])
    service, session = _service(tmp_path, author)
    _add_card(service, "rf_cash_structuring", approved=True)
    _add_card(service, "rf_funnel_account", approved=False)
    _plant(service.paths.runs / "segment_draft_1")
    job_id = service.draft_segment(session, "Corner shops", "Small local shops that take some cash",
                                   ["rf_cash_structuring", "rf_funnel_account"])
    job = jobs.get(service.store, job_id)
    assert "rf_cash_structuring" not in json.dumps(job["payload"])  # the job carries kinds only
    assert jobs.run_pending(service) == 1
    assert jobs.get(service.store, job_id)["state"] == "done", jobs.get(service.store, job_id)["error"]
    seen = " ".join(author.seen().split())
    for text in _card_texts():
        assert text not in seen, text
    for call in author.calls:
        assert STALE not in call["files"]


def test_planned_kinds_arrive_as_activity_words(tmp_path):
    author = FakeAuthor([{"template.json": SHOPS}])
    service, session = _service(tmp_path, author)
    _add_card(service, "rf_cash_structuring", approved=False)  # R92: an unapproved card is enough
    job_id = service.draft_segment(session, "Corner shops", "Small local shops", ["rf_cash_structuring"])
    assert jobs.get(service.store, job_id)["payload"]["planned_kinds"] == ["CASH_DEPOSIT"]
    jobs.run_pending(service)
    assert "cash deposits" in author.calls[0]["message"]
    template = service.segment("corner_shops")
    assert (template.version, template.planned_kinds) == (1, {"CASH_DEPOSIT"})
    row = service.store.one("SELECT state, about_revision FROM segments WHERE segment_id = 'corner_shops'")
    assert (row["state"], row["about_revision"]) == ("draft", 1)


def test_an_unknown_planned_card_is_refused(tmp_path):
    service, session = _service(tmp_path, FakeAuthor([{"template.json": SHOPS}]))
    with pytest.raises(AppError):
        service.draft_segment(session, "Corner shops", "Small local shops", ["rf_nothing_here"])


def test_an_invalid_draft_is_repaired_then_refused(tmp_path):
    author = FakeAuthor([{"template.json": _with(employees={"low": 5, "high": 1})}])
    service, session = _service(tmp_path, author)
    job_id = service.draft_segment(session, "Corner shops", "Small local shops", [])
    with pytest.raises(AppError, match="low value"):
        service.run_segment_draft_job(jobs.get(service.store, job_id))
    assert len(author.calls) == 3
    assert "low value (5) is above the high value (1)" in author.calls[1]["message"]
    assert service.store.one("SELECT * FROM segments WHERE segment_id = 'corner_shops'") is None


def test_the_widening_job_redrafts_the_approved_version(tmp_path):
    widened = {**json.loads(json.dumps(BUILTIN["retail_salaried"].to_dict()))}
    widened["settings"]["foreign_wires_per_year"] = {"low": 1, "high": 4}
    widened["settings"]["foreign_countries"] = ["MX"]
    author = FakeAuthor([{"template.json": widened}])
    service, session = _service(tmp_path, author)
    service.ensure_builtin_segments()
    service.approve_segment(session, "retail_salaried")
    job_id = jobs.submit(service.store, "segment_draft", payload={
        "segment_id": "retail_salaried", "base_version": 1, "planned_kinds": ["FOREIGN", "WIRE_IN", "WIRE_OUT"],
        "added_kinds": ["FOREIGN", "WIRE_OUT"], "about_revision": 1})
    jobs.run_pending(service)
    assert jobs.get(service.store, job_id)["state"] == "done", jobs.get(service.store, job_id)["error"]
    template = service.segment("retail_salaried")
    assert template.version == 2 and template.planned_kinds == {"FOREIGN", "WIRE_IN", "WIRE_OUT"}
    assert "payments to or from other countries" in author.calls[0]["message"]
    assert json.loads(author.calls[0]["files"]["template.json"])["settings"]["housing_payment"]


def test_suggestions_are_stored_with_coming_later(tmp_path):
    items = [{"name": f"S{i}", "description": "Who they are.", "expressible": i != 2,
              "reason": "" if i != 2 else "Not in the settings yet."} for i in range(3)]
    service, session = _service(tmp_path, FakeAuthor([{"suggestions.json": {"suggestions": items}}]))
    job_id = service.suggest_segments(session)
    jobs.run_pending(service)
    assert jobs.get(service.store, job_id)["state"] == "done"
    stored = service.segment_suggestions()
    assert stored["about_revision"] == 1
    assert [s["coming_later"] for s in stored["items"]] == [False, False, True]
    assert stored["items"][2]["reason"] == "Not in the settings yet."


def test_suggesting_needs_the_institution_kind(tmp_path):
    service = Service(AppPaths(tmp_path / "home"), token=TOKEN, port=PORT,
                      author_factory=lambda: FakeAuthor([{}]))
    service.store.set_setting("institution_confirmed", True)
    session = service.open_session(TOKEN, HEADERS)
    with pytest.raises(AppError, match="kind"):
        service.suggest_segments(session)


def test_ask_more_then_answers_make_a_new_draft(tmp_path):
    question = {"setting": "cash_share_of_receipts", "text": "How much of their takings is cash?"}
    author = FakeAuthor([
        {"template.json": SHOPS},
        {"questions.json": {"questions": [question]}},
        {"template.json": _with(cash_share_of_receipts={"low": 0.3, "high": 0.4})},
    ])
    service, session = _service(tmp_path, author)
    service.draft_segment(session, "Corner shops", "Small local shops", [])
    jobs.run_pending(service)
    service.ask_more(session, "corner_shops")
    jobs.run_pending(service)
    assert service.segment_questions("corner_shops") == [question]
    with pytest.raises(AppError):
        service.answer_questions(session, "corner_shops", {"rent": "Cheap."})  # not asked
    job_id = service.answer_questions(session, "corner_shops", {"cash_share_of_receipts": "About a third."})
    jobs.run_pending(service)
    assert jobs.get(service.store, job_id)["state"] == "done", jobs.get(service.store, job_id)["error"]
    assert "About a third." in author.calls[2]["message"]
    template = service.segment("corner_shops")
    assert template.version == 2 and template.settings["cash_share_of_receipts"].low == 0.3


def test_drafting_needs_a_session(tmp_path):
    service, _ = _service(tmp_path, FakeAuthor([{}]))
    with pytest.raises(AppError):
        service.draft_segment(None, "Corner shops", "Small local shops", [])


def test_dropped_kinds_are_recorded_and_unfit_flags_explained(tmp_path):
    """Planning a red flag a business segment can't hold here: the drop is recorded and explained (R89, R92)."""
    shops = _with(foreign_supplier_share={"low": 0.0, "high": 0.0})
    author = FakeAuthor([{"template.json": shops}])
    service, session = _service(tmp_path, author)
    profile = Profile.default().to_dict()
    profile["offered"] = [c for c in profile["offered"] if c != "WIRE_OUT"]
    profile.get("limits", {}).pop("WIRE_OUT", None)
    service.save_institution(session, Profile.from_dict(profile))
    _add_card(service, "rf_funnel_account", approved=False)
    job_id = service.draft_segment(session, "Corner shops", "Small local shops", ["rf_funnel_account"])
    payload = json.dumps(jobs.get(service.store, job_id)["payload"]).lower()
    assert "funnel" not in payload and "rf_" not in payload  # kinds only: no card id or name
    warnings = service.draft_warnings(job_id)
    assert warnings == [("Funnel account needs cash withdrawals at a teller, wires sent and person-to-person "
                         "payments sent, which no segment setting can make at this institution.")]
    jobs.run_pending(service)
    assert jobs.get(service.store, job_id)["state"] == "done", jobs.get(service.store, job_id)["error"]
    notes = service.segment_draft_notes("corner_shops")
    assert set(notes["dropped_kinds"]) == {"ATM_WITHDRAWAL", "CASH_WITHDRAWAL", "P2P_OUT", "WIRE_OUT"}
    lines = service.segment_planned_fit("corner_shops")
    assert lines[0] == warnings[0]
    assert any(line.startswith("Funnel account won't fit Corner shops: no setting for business customers makes")
               for line in lines)
    assert all("rf_" not in line for line in lines)
    audit = service.store.all("SELECT * FROM audit WHERE event = 'segment_saved'")
    assert "dropped_kinds" in audit[-1]["record"]

    # an answers redraft keeps the warnings and the fit lines, recomputed from the stored cards
    question = {"setting": "cash_share_of_receipts", "text": "How much of their takings is cash?"}
    author.turns = [{"questions.json": {"questions": [question]}},
                    {"template.json": _with(foreign_supplier_share={"low": 0.0, "high": 0.0},
                                            cash_share_of_receipts={"low": 0.3, "high": 0.4})}]
    service.ask_more(session, "corner_shops")
    jobs.run_pending(service)
    redraft = service.answer_questions(session, "corner_shops", {"cash_share_of_receipts": "About a third."})
    assert "funnel" not in json.dumps(jobs.get(service.store, redraft)["payload"]).lower()
    jobs.run_pending(service)
    assert jobs.get(service.store, redraft)["state"] == "done", jobs.get(service.store, redraft)["error"]
    assert service.segment_planned_fit("corner_shops", 2) == lines


def test_an_answers_redraft_records_what_changed(tmp_path):
    question = {"setting": "cash_share_of_receipts", "text": "How much of their takings is cash?"}
    author = FakeAuthor([
        {"template.json": SHOPS},
        {"questions.json": {"questions": [question]}},
        {"template.json": _with(cash_share_of_receipts={"low": 0.3, "high": 0.4})},
    ])
    service, session = _service(tmp_path, author)
    service.draft_segment(session, "Corner shops", "Small local shops", [])
    jobs.run_pending(service)
    service.ask_more(session, "corner_shops")
    jobs.run_pending(service)
    service.answer_questions(session, "corner_shops", {"cash_share_of_receipts": "About a third."})
    jobs.run_pending(service)
    assert service.segment_draft_notes("corner_shops", 2)["changed"] == ["Share of receipts paid in cash"]


# ------------------------------------------------------------------ widening keeps activity (Codex I8)
def _card_only() -> SegmentTemplate:
    return SegmentTemplate.from_dict(_base_dict(
        BUILTIN["small_business"], cash_share_of_receipts={"low": 0.0, "high": 0.0},
        card_share_of_receipts={"low": 1.0, "high": 1.0}, check_share_of_receipts={"low": 0.0, "high": 0.0}))


def test_a_widening_that_drops_existing_activity_is_refused(tmp_path):
    """Card-only to cash-only: both changes look forced (the shares must add to 100%), but card
    receipts would vanish."""
    base = _card_only()
    assert "ACH_CREDIT" in base.kinds() and "CASH_DEPOSIT" not in base.kinds()
    cash_only = _base_dict(base, cash_share_of_receipts={"low": 1.0, "high": 1.0},
                           card_share_of_receipts={"low": 0.0, "high": 0.0})
    author = FakeAuthor([{"template.json": cash_only}])
    with pytest.raises(SegmentAuthorError) as info:
        draft(base.name, base.description, ABOUT, Profile.default(), frozenset({"CASH_DEPOSIT"}), author,
              tmp_path / "ws", base=base, added_kinds=frozenset({"CASH_DEPOSIT"}))
    assert "card" in str(info.value).lower() and "keep" in str(info.value)


def test_a_widening_that_rebalances_shares_but_keeps_every_activity_is_accepted(tmp_path):
    base = _card_only()
    cash_only = _base_dict(base, cash_share_of_receipts={"low": 1.0, "high": 1.0},
                           card_share_of_receipts={"low": 0.0, "high": 0.0})
    mixed = _base_dict(base, cash_share_of_receipts={"low": 0.05, "high": 0.2},
                       card_share_of_receipts={"low": 0.8, "high": 1.0})
    author = FakeAuthor([{"template.json": cash_only}, {"template.json": mixed}])
    result = draft(base.name, base.description, ABOUT, Profile.default(), frozenset({"CASH_DEPOSIT"}), author,
                   tmp_path / "ws", base=base, added_kinds=frozenset({"CASH_DEPOSIT"}))
    assert "card" in author.calls[1]["message"].lower()  # the repair names the activity it dropped
    assert base.kinds() | {"CASH_DEPOSIT"} <= result.template.kinds()
    assert "card_share_of_receipts" in result.forced  # kept: the shares must still add up to 100%


# ------------------------------------------------------------------ the "about" revision of a draft (Codex minor)
def test_a_draft_records_the_about_revision_the_author_was_given(tmp_path):
    class ChangingAuthor(FakeAuthor):
        """Saves a new "about" revision while the model call is in flight."""

        def run(self, **kwargs):
            service.save_institution_about(session, "regional", ["retail", "commercial real estate"])
            return super().run(**kwargs)

    author = ChangingAuthor([{"template.json": SHOPS}])
    service, session = _service(tmp_path, author)
    job_id = service.draft_segment(session, "Corner shops", "Small local shops", [])
    jobs.run_pending(service)
    assert jobs.get(service.store, job_id)["state"] == "done", jobs.get(service.store, job_id)["error"]
    assert "community" in author.calls[0]["message"] and "regional" not in author.calls[0]["message"]
    assert service.institution_about()["revision"] == 2
    row = service.store.one("SELECT about_revision FROM segments WHERE segment_id = 'corner_shops'")
    assert row["about_revision"] == 1  # what the author saw, not what was saved meanwhile
    [saved] = [e for e in service.audit("segment:corner_shops") if e["event"] == "segment_saved"]
    assert saved["record"]["about_revision"] == 1
