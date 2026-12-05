"""The "Customer segments" page, the segment choice on "Create test data" and the institution's kind (AppTest).

No model calls: ``check_segments`` is a fake, and author jobs are only queued, never run.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from redflag_sim.app import jobs
from redflag_sim.app.ui import common
from redflag_sim.segments import checks
from redflag_sim.segments.builtin import BUILTIN
from redflag_sim.segments.checks import Clash
from redflag_sim.segments.template import Range
from redflag_sim.segments.vocabulary import SETTINGS

from .conftest import HEADERS, TOKEN
from .test_runs_service import approve_directly, make_runs_service
from .test_segments_service import FakeChecks, _foreign_card, _widened, _without

HOME = Path(common.__file__).with_name("Home.py")
STRUCT, FUNNEL, FOREIGN = "rf_cash_structuring", "rf_funnel_account", "rf_foreign_wires"
RETAIL, BUSINESS, ABROAD = "retail_salaried", "small_business", "retail_abroad"
SEGMENT_LABEL = "Customer segments to draw customers from"
YES, NO = "Yes, add it", "No, leave it out of this segment"


@pytest.fixture
def fake_checks(monkeypatch):
    fake = FakeChecks()
    monkeypatch.setattr(checks, "check_segments", fake)
    return fake


@pytest.fixture
def ui(tmp_path, monkeypatch, fake_checks):
    service = make_runs_service(tmp_path / "home")
    monkeypatch.setattr(common, "SERVICE_OVERRIDE", service)
    monkeypatch.setattr(common, "HEADERS_OVERRIDE", HEADERS)
    return service, service.open_session(TOKEN, HEADERS)


def _app(page: str, **state) -> AppTest:
    at = AppTest.from_file(str(HOME), default_timeout=60)
    at.query_params["token"] = TOKEN
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    at.switch_page(f"pages/{page}.py").run()
    assert not at.exception, at.exception
    return at


def _text(at: AppTest) -> str:
    parts = [e.value for kind in ("markdown", "caption", "info", "warning", "success", "error", "title", "text",
                                  "subheader", "header")
             for e in getattr(at, kind)]
    return "\n".join(str(p) for p in parts)


def _labels(at: AppTest) -> list[str]:
    out = []
    for kind in ("button", "number_input", "text_input", "text_area", "multiselect", "selectbox", "radio",
                 "checkbox", "toggle"):
        out += [w.label for w in getattr(at, kind)]
    out += [link.proto.label for link in at.get("page_link")]
    return out


def _button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def _segment_select(at: AppTest):
    return next(m for m in at.multiselect if m.label == SEGMENT_LABEL)


def _flag_select(at: AppTest):
    return next(m for m in at.multiselect if m.label == "Red flags to include")


def _abroad():
    """A third segment whose customers already send wires abroad."""
    return dataclasses.replace(_widened(BUILTIN[RETAIL]), segment_id=ABROAD, name="Families abroad",
                               description="Salaried customers who send money to family abroad")


# ------------------------------------------------------------------ the segment page
@pytest.mark.parametrize("segment_id", [RETAIL, BUSINESS])
def test_the_page_shows_no_setting_keys_or_yaml(ui, segment_id):
    service, _ = ui
    approve_directly(service, STRUCT)
    at = _app("segments", segment_id=segment_id)
    shown = _text(at) + "\n" + "\n".join(_labels(at))
    template = service.segment(segment_id)
    for key in template.settings:
        assert SETTINGS[key].label in shown, key
    for key in SETTINGS:
        if "_" in key:  # one-word keys ("rent", "employees") are plain words in their labels
            assert key not in shown, key
    for word in ("yaml", "segment_id", "planned_kinds", "customer_type", "rf_", segment_id, "{", "low:"):
        assert word not in shown, word
    assert template.name in shown and "Approve" in shown


def test_the_preview_and_controls_make_a_new_version(ui):
    service, _ = ui
    at = _app("segments", segment_id=RETAIL)
    assert any(c.proto for c in at.get("arrow_data_frame")) or at.dataframe  # the sample month
    high = next(n for n in at.number_input if n.label == "Share of income received in cash, highest")
    assert high.value == 10.0  # a share, shown as a percentage
    high.set_value(20.0).run()
    _button(at, "Save changes").click().run()
    assert not at.exception, at.exception
    template = service.segment(RETAIL)
    assert template.version == 2 and template.settings["cash_income_share"].high == pytest.approx(0.2)


def test_approve_is_disabled_while_the_draft_has_problems(ui):
    service, session = ui
    service.save_institution(session, _without("CHECK_DEPOSIT"))  # small businesses bank checks
    at = _app("segments", segment_id=BUSINESS)
    approve = _button(at, "Approve this segment")
    assert approve.disabled
    assert SETTINGS["check_share_of_receipts"].label in _text(at) and "does not offer" in _text(at)

    at = _app("segments", segment_id=RETAIL)
    approve = _button(at, "Approve this segment")
    assert not approve.disabled
    approve.click().run()
    assert not at.exception, at.exception
    assert [t.segment_id for t in service.approved_segments()] == [RETAIL]


def test_a_clash_is_shown_with_its_example_and_a_card_link(ui, fake_checks):
    service, session = ui
    approve_directly(service, STRUCT)
    approve_directly(service, FUNNEL)
    fake_checks.clashes = [Clash(STRUCT, (RETAIL,), "fires_on_ordinary",
                                 f"Ordinary customers in Retail salaried trigger the {STRUCT} detector.")]
    service.approve_segment(session, RETAIL)
    jobs.run_pending(service)
    at = _app("segments", segment_id=RETAIL)
    text = _text(at)
    assert "Ordinary customers in Retail salaried trigger the Cash structuring detector." in text
    assert STRUCT not in text
    assert not any(b.label == "Open Funnel account" for b in at.button)
    _button(at, "Open Cash structuring").click().run()
    assert not at.exception, at.exception
    assert at.session_state["card_id"] == STRUCT
    assert at.title[0].value == "Approve"


def test_suggestions_show_coming_later_with_the_reason_and_drafting_lists_every_card(ui):
    service, session = ui
    approve_directly(service, STRUCT)
    service.import_card(session, service.paths.card_dir(STRUCT).parents[1].parent / "nowhere") if False else None
    service.store.set_setting("segment_suggestions", {"about_revision": 1, "items": [
        {"name": "Corner shops", "description": "Small cash-heavy shops", "expressible": True, "reason": "",
         "coming_later": False},
        {"name": "Crypto exchanges", "description": "Virtual currency businesses", "expressible": False,
         "reason": "the settings can't describe virtual currency yet", "coming_later": True},
    ]})
    at = _app("segments")
    text = _text(at)
    assert "Crypto exchanges" in text and "the settings can't describe virtual currency yet" in text
    assert not any("Crypto exchanges" in b.label for b in at.button)
    next(b for b in at.button if b.label == "Draft Corner shops").click().run()
    assert at.text_input[0].value == "Corner shops"
    planned = next(m for m in at.multiselect if m.label.startswith("Red flags you plan to test"))
    assert "Cash structuring" in planned.options
    assert any("Add red flags" in label for label in _labels(at))
    planned.select("Cash structuring").run()
    _button(at, "Draft this segment").click().run()
    assert not at.exception, at.exception
    [job] = service.store.all("SELECT * FROM jobs WHERE kind = 'segment_draft'")
    assert '"name": "Corner shops"' in job["payload"]
    assert "waiting for the worker" in _text(at)


def test_draft_notes_and_planned_fit_lines_are_shown(ui):
    service, _ = ui
    service.store.set_setting("segment_draft_notes", {RETAIL: {"1": {
        "planned_card_ids": [STRUCT], "dropped_kinds": ["CHECK_DEPOSIT"], "changed": ["Monthly income"],
        "forced": ["Check deposits per month"],
        "planned_fit": ["Funnel account won't fit Retail salaried: its customers have no cash."]}}})
    text = _text(_app("segments", segment_id=RETAIL))
    assert "Funnel account won't fit Retail salaried" in text
    assert "check deposit" in text.lower() and "Monthly income" in text and "Check deposits per month" in text
    assert "Cash structuring" in text and "CHECK_DEPOSIT" not in text


def test_ask_me_more_queues_questions_and_answers_queue_a_redraft(ui):
    service, _ = ui
    at = _app("segments", segment_id=RETAIL)
    _button(at, "Ask me more").click().run()
    [job] = service.store.all("SELECT * FROM jobs WHERE kind = 'segment_questions'")
    service.store.run("UPDATE jobs SET state = 'done' WHERE id = ?", job["id"])
    service.store.set_setting("segment_questions", {RETAIL: {"version": 1, "questions": [
        {"setting": "monthly_income", "text": "What do most of these customers earn a month?"}]}})
    at = _app("segments", segment_id=RETAIL)
    answer = next(t for t in at.text_input if t.label == "What do most of these customers earn a month?")
    answer.input("About $4,000").run()
    _button(at, "Send my answers").click().run()
    assert not at.exception, at.exception
    [draft] = service.store.all("SELECT * FROM jobs WHERE kind = 'segment_draft'")
    assert "About $4,000" in draft["payload"]


# ------------------------------------------------------------------ the run form
def test_the_run_form_requires_a_segment_and_lists_only_approved_ones(ui):
    service, session = ui
    approve_directly(service, STRUCT)
    service.approve_segment(session, RETAIL)
    jobs.run_pending(service)
    at = _app("runs")
    assert _segment_select(at).options == ["Retail salaried"]  # Small business is still a draft
    _flag_select(at).select("Cash structuring").run()
    _segment_select(at).set_value([]).run()
    _button(at, "Start the run").click().run()
    assert "Choose at least one customer segment" in _text(at)
    assert service.runs() == []
    _segment_select(at).select("Retail salaried").run()
    _button(at, "Start the run").click().run()
    assert not at.exception, at.exception
    [run] = service.runs()
    assert [s["segment_id"] for s in run["spec"]["segments"]] == [RETAIL]


def test_the_run_form_points_to_segments_when_none_is_approved(ui):
    service, _ = ui
    approve_directly(service, STRUCT)
    at = _app("runs")
    assert "Approve at least one customer segment" in _text(at)
    assert any("customer segments" in label.lower() for label in _labels(at))
    assert not any(b.label == "Start the run" for b in at.button)


def _widening_setup(service, session):
    _foreign_card(service)
    service.save_draft(session, _abroad())
    service.approve_segment(session, RETAIL)
    service.approve_segment(session, ABROAD)
    jobs.run_pending(service)
    at = _app("runs")
    _flag_select(at).select("Foreign wires").run()
    _segment_select(at).set_value(["Families abroad", "Retail salaried"]).run()
    _button(at, "Start the run").click().run()
    assert not at.exception, at.exception
    return at


def test_a_widening_offer_shows_yes_and_no_and_no_lets_the_run_start(ui):
    service, session = ui
    at = _widening_setup(service, session)
    text = _text(at)
    assert "Retail salaried customers have no " in text and "Foreign wires needs" in text
    assert FOREIGN not in text and "WIRE_OUT" not in text
    assert service.runs() == []
    assert any(b.label == YES for b in at.button)
    _button(at, NO).click().run()
    assert not any(b.label == NO for b in at.button)
    assert "left out of Retail salaried" in _text(at)
    _button(at, "Start the run").click().run()
    assert not at.exception, at.exception
    [run] = service.runs()
    assert run["left_out"] == {FOREIGN: [RETAIL]}


def test_yes_to_a_widening_offer_drafts_a_new_version_and_links_to_it(ui):
    service, session = ui
    at = _widening_setup(service, session)
    _button(at, YES).click().run()
    assert not at.exception, at.exception
    [job] = service.store.all("SELECT * FROM jobs WHERE kind = 'segment_draft'")
    assert RETAIL in job["payload"]
    assert any("review and approve" in label.lower() for label in _labels(at))
    assert at.session_state["segment_id"] == RETAIL
    assert service.runs() == []


def test_a_failed_widening_draft_is_cleared_and_its_error_shown(ui):
    service, session = ui
    at = _widening_setup(service, session)
    _button(at, YES).click().run()
    [job] = service.store.all("SELECT * FROM jobs WHERE kind = 'segment_draft'")
    service.store.run("UPDATE jobs SET state = 'failed', error = ? WHERE id = ?",
                      "AppError: Retail salaried can't be described with the settings yet (coming later): "
                      "wires abroad.",
                      job["id"])
    at.run()
    assert not at.exception, at.exception
    text = _text(at)
    assert "can't be described with the settings yet" in text and "AppError" not in text
    assert "is being drafted" not in text
    assert not any("review and approve" in label.lower() for label in _labels(at))
    at.run()
    assert "can't be described with the settings yet" not in _text(at)  # shown once, then cleared


# ------------------------------------------------------------------ the institution's kind (R83)
def test_institution_kind_and_lines_are_saved(ui):
    service, _ = ui
    at = _app("institution")
    kind = next(r for r in at.radio if r.label == "What kind of institution is this?")
    assert "Regional bank" in kind.options
    kind.set_value("Regional bank").run()
    next(t for t in at.text_area if t.label.startswith("Main lines of business")).input(
        "Retail banking\nSmall business\n").run()
    _button(at, "Save kind and lines of business").click().run()
    assert not at.exception, at.exception
    about = service.institution_about()
    assert about["kind"] == "regional" and about["lines"] == ["Retail banking", "Small business"]
    assert service.institution().version == 0 or not service.paths.institution.is_file()
    at = _app("institution")
    assert next(r for r in at.radio if r.label == "What kind of institution is this?").value == "Regional bank"


def test_the_navigation_lists_customer_segments_after_your_institution():
    source = HOME.read_text()
    assert source.index('"pages/institution.py"') < source.index('"pages/segments.py"') < source.index(
        '"pages/home.py"')


# ------------------------------------------------------------------ the check's state (R96)
def _check_text(at: AppTest) -> str:
    return _text(at).split("Checked against the approved red flags", 1)[1]


def test_the_check_state_is_shown_and_never_reads_as_no_clash_until_settled(ui):
    service, session = ui
    approve_directly(service, STRUCT)
    service.approve_segment(session, RETAIL)  # queues the check
    assert service.segment_check_state() == "pending"
    text = _check_text(_app("segments", segment_id=RETAIL))
    assert "Checking the approved red flags" in text and "no approved red flag clashes" not in text

    service.store.run("UPDATE jobs SET state = 'failed' WHERE kind = 'segment_check'")  # the worker died
    assert service.segment_check_state() == "failed"
    text = _check_text(_app("segments", segment_id=RETAIL))
    assert "The last check didn't finish" in text and "no approved red flag clashes" not in text

    service.store.run("DELETE FROM segment_checks")
    assert service.segment_check_state() == "none"
    text = _check_text(_app("segments", segment_id=RETAIL))
    assert "Not checked yet" in text and "no approved red flag clashes" not in text

    service.queue_segment_checks()
    jobs.run_pending(service)
    assert service.segment_check_state() == "passed"
    assert "no approved red flag clashes" in _check_text(_app("segments", segment_id=RETAIL))


def test_unchanged_controls_offer_no_save_and_odd_values_still_render(ui):
    service, _ = ui
    template = dataclasses.replace(BUILTIN[BUSINESS], settings={
        **BUILTIN[BUSINESS].settings, "cash_share_of_receipts": Range(0.0333, 0.1567)})
    service.store.run("UPDATE segments SET template = ? WHERE segment_id = ?",
                      json.dumps(template.to_dict()), BUSINESS)
    at = _app("segments", segment_id=BUSINESS)
    assert not any(b.label == "Save changes" for b in at.button)  # nothing changed

    data = BUILTIN[RETAIL].to_dict()
    data["settings"]["cash_income_share"] = {"low": 0.0, "high": 1.5}  # out of range: a problem, not a crash
    data["settings"]["income_source"] = ["salary", "odd_value"]
    service.store.run("UPDATE segments SET template = ? WHERE segment_id = ?", json.dumps(data), RETAIL)
    at = _app("segments", segment_id=RETAIL)
    text = _text(at)
    assert "cannot be more than 100%" in text
    assert "self employed" in text and "self_employed" not in text  # choices in plain words
    assert _button(at, "Approve this segment").disabled
    high = next(n for n in at.number_input if n.label == "Share of income received in cash, highest")
    assert high.value == 100.0
