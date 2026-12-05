"""Streamlit pages with AppTest: the token gate, each step's page, highlighting, approval, no leaks."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from redflag_sim.app.ui import common

from .conftest import HEADERS, REPO, TOKEN, make_service

HOME = Path(common.__file__).with_name("Home.py")
CARD = "rf_cash_structuring"
PAGES = ["institution", "segments", "home", "add", "triage", "meaning", "check", "behavior", "edge", "approve", "runs", "results", "technical",
         "settings"]


@pytest.fixture
def ui(reviewed_home, tmp_path, monkeypatch):
    home = tmp_path / "home"
    shutil.copytree(reviewed_home, home)
    service = make_service(home)
    monkeypatch.setattr(common, "SERVICE_OVERRIDE", service)
    monkeypatch.setattr(common, "HEADERS_OVERRIDE", HEADERS)
    session = service.open_session(TOKEN, HEADERS)
    # A second card, still a draft, for the draft-state pages.
    service.import_card(session, REPO / "cards" / "rf_funnel_account")
    return service, session


def _app(page: str = "home", card: str | None = CARD, token: str | None = TOKEN) -> AppTest:
    at = AppTest.from_file(str(HOME), default_timeout=60)
    if token is not None:
        at.query_params["token"] = token
    if card is not None:
        at.session_state["card_id"] = card
    at.run()
    if page != "home":
        at.switch_page(f"pages/{page}.py").run()
    assert not at.exception, at.exception
    return at


def _text(at: AppTest) -> str:
    parts = [e.value for kind in ("markdown", "caption", "info", "warning", "success", "error", "title", "text",
                                  "subheader", "header")
             for e in getattr(at, kind)]
    parts += [str(e.value) for e in at.code]
    return "\n".join(str(p) for p in parts)


def test_without_the_launch_token_only_the_launcher_message_shows(ui) -> None:
    for token in (None, "wrong"):
        at = AppTest.from_file(str(HOME), default_timeout=60)
        if token:
            at.query_params["token"] = token
        at.run()

        assert "open the app from the launcher" in _text(at)
        assert "Your red flags" not in _text(at)


def test_home_lists_cards_and_explains_the_steps(ui) -> None:
    at = _app()

    text = _text(at)
    assert "Your red flags" in text and CARD in text and "rf_funnel_account" in text
    assert "Ready for your review" in text and "Draft: check what it means" in text
    assert "You never need to read code" in text


@pytest.mark.parametrize("page", PAGES)
def test_every_page_says_what_is_decided_and_renders(ui, page: str) -> None:
    at = _app(page)

    assert at.title, page
    if page in ("institution", "segments", "add", "triage", "meaning", "check", "behavior", "edge", "approve", "runs", "results"):
        assert "What you are" in _text(at), page


def test_meaning_page_for_a_draft_shows_editable_numbers_and_confirm(ui) -> None:
    service, _ = ui
    at = _app("meaning", card="rf_funnel_account")

    assert len(at.number_input) >= 5
    assert "different states" in _text(at)
    confirm = next(b for b in at.button if "confirm" in b.label)
    confirm.click().run()

    assert service.card_state("rf_funnel_account") == "meaning_approved"


def test_pages_for_other_states_point_to_the_right_step(ui) -> None:
    at = _app("check", card=CARD)  # behavior_review: the check already passed
    assert "Ready for your review" in _text(at)
    # Its edge question is open, so that comes first (R65).
    assert any("Edge questions" in link.label for link in at.get("page_link"))

    at = _app("behavior", card="rf_funnel_account")  # draft
    assert any("Meaning" in link.label for link in at.get("page_link"))


def test_highlighted_rows_match_the_deciding_transactions(ui) -> None:
    service, _ = ui
    at = _app("behavior")

    scenarios = service.scenarios(CARD)
    frames = at.dataframe
    assert len(frames) == len(scenarios)
    for frame, scenario in zip(frames, scenarios, strict=True):
        df = frame.value.data if hasattr(frame.value, "data") else frame.value
        expected = ["★" if r.txn_id in scenario.deciding_ids else "" for r in scenario.rows]
        assert df["Deciding"].tolist() == expected
        assert "txn_id" not in df.columns


def test_approve_button_only_when_the_state_machine_allows(ui) -> None:
    service, session = ui
    at = _app("approve")
    assert not [b for b in at.button if b.label == "Approve this red flag"]
    assert "Not ready yet" in _text(at)
    assert any("Review examples" in link.label for link in at.get("page_link"))

    for s in service.scenarios(CARD):
        service.answer_scenario(session, CARD, s.id, "agree")
    for q in service.questions(CARD):
        service.exclude_edge(session, CARD, q.id)
    at = _app("approve")
    [button] = [b for b in at.button if b.label == "Approve this red flag"]
    button.click().run()

    assert service.card_state(CARD) == "approved"
    assert "Approved by" in _text(at)


def test_no_page_leaks_keys_sql_or_evidence(ui) -> None:
    service, session = ui
    secret = "sk-test-secret-value-1234567890"
    service.set_api_key(session, "openai", secret)
    sql = service.detector_sql(CARD)
    assert sql

    for page in PAGES:
        at = _app(page)
        text = _text(at) + "".join(str(e.value) for e in at.text_input)
        assert secret not in text, page
        if page != "technical":
            assert "SELECT" not in text and sql[:40] not in text, page
        assert "evidence.csv" not in text and "answer/" not in text, page
    assert sql.strip()[:40] in _text(_app("technical"))


def test_triage_shows_what_happened_to_an_override(ui) -> None:
    service, _ = ui
    sid = service.store.run("INSERT INTO submissions(document, kind, created) VALUES ('Doc', 'text', 'now')")
    service.store.run(
        "INSERT INTO intake_items(submission_id, statement, citation, triage, reason, status, card_id, override, created)"
        " VALUES (?, 'Foreign-agent-directed round payments', '', 'profile', 'The AI could not draft a valid card: x',"
        " 'needs_attention', NULL, 'profile', 'now')", sid)
    service.store.run(
        "INSERT INTO intake_items(submission_id, statement, citation, triage, reason, status, card_id, override, created)"
        " VALUES (?, 'Cash structuring', '', 'transactions', 'Visible.', 'draft', 'rf_cash_structuring', NULL, 'now')",
        sid)

    at = _app("triage")

    text = _text(at)
    assert "could not draft a card yet" in text
    assert any(b.label == "Try again" for b in at.button)
    assert "Draft card ready" in text and "rf_cash_structuring" in text
    assert any("check the meaning" in link.label for link in at.get("page_link"))


def test_a_failed_check_says_what_went_wrong_and_what_to_do(ui) -> None:
    import json

    service, _ = ui
    summary = service.stage_a_summary(CARD)
    summary["passed"] = False
    summary["sweep_rows"] = [{"variant": "deposit_amount=10000.01", "probes": ["c2.min_amount"], "expected": "fire",
                              "actual": "silent", "status": "detector_failure", "edge_question": []}]
    service.store.run("UPDATE stage_a SET passed = 0, summary = ? WHERE card_id = ?", json.dumps(summary), CARD)
    service.store.run("UPDATE cards SET state = 'needs_attention' WHERE id = ?", CARD)

    at = _app("check")

    text = _text(at)
    assert "The last check did not pass" in text
    assert "amount of each deposit: $10,000.01" in text
    assert "should be flagged; the detector said not flagged" in text
    assert "What you can do" in text
    assert any("Change the meaning" in link.label for link in at.get("page_link"))


def test_meaning_warns_about_a_misdrafted_rule_and_lets_the_user_fix_it(ui, tmp_path) -> None:
    import copy

    import yaml
    from stage_a.test_round_amounts import ROUND_WIRES

    service, session = ui
    data = copy.deepcopy(ROUND_WIRES)
    data["conditions"][2]["params"]["rounding_unit"]["comparison"] = "=="
    source = tmp_path / "rf_round_wires"
    source.mkdir()
    (source / "card.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    service.import_card(session, source)

    at = _app("meaning", card="rf_round_wires")
    assert "look mis-drafted" in _text(at) and 'choose the rule "a multiple of"' in _text(at)
    rule = next(s for s in at.selectbox if s.key == "c_c3.rounding_unit")
    rule.set_value("multiple_of").run()
    next(b for b in at.button if b.label == "Save changes").click().run()

    card = service.card("rf_round_wires")
    assert card.param("c3.rounding_unit").comparison == "multiple_of" and card.version == 2
    assert "look mis-drafted" not in _text(_app("meaning", card="rf_round_wires"))


def test_an_update_while_running_asks_for_a_restart(ui, monkeypatch) -> None:
    from redflag_sim.app.stamp import STAMP_ENV

    monkeypatch.setenv(STAMP_ENV, "0-0")  # the app started with older code

    at = AppTest.from_file(str(HOME), default_timeout=60)
    at.query_params["token"] = TOKEN
    at.run()

    assert not at.exception
    text = _text(at)
    assert "updated while it was running" in text and "uv run redflag-sim app" in text
    assert "Your red flags" not in text


def test_meaning_edits_the_near_round_tolerance_as_a_percent(ui, tmp_path) -> None:
    import copy

    import yaml
    from stage_a.test_round_amounts import ROUND_WIRES

    service, session = ui
    source = tmp_path / "rf_round_wires"
    source.mkdir()
    (source / "card.yaml").write_text(yaml.safe_dump(copy.deepcopy(ROUND_WIRES), sort_keys=False))
    service.import_card(session, source)

    at = _app("meaning", card="rf_round_wires")
    tolerance = next(n for n in at.number_input if n.key == "t_c3.rounding_unit")
    assert tolerance.value == 0
    tolerance.set_value(5.0).run()
    next(b for b in at.button if b.label == "Save changes").click().run()

    assert service.card("rf_round_wires").param("c3.rounding_unit").tolerance == 0.05
    assert "±$5" in _text(_app("meaning", card="rf_round_wires"))


def test_choosing_a_multiple_of_shows_the_tolerance_before_saving(ui, tmp_path) -> None:
    import copy

    import yaml
    from stage_a.test_round_amounts import ROUND_WIRES

    service, session = ui
    data = copy.deepcopy(ROUND_WIRES)
    data["conditions"][2]["params"]["rounding_unit"]["comparison"] = "=="  # the mis-drafted live card
    source = tmp_path / "rf_round_wires"
    source.mkdir()
    (source / "card.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    service.import_card(session, source)

    at = _app("meaning", card="rf_round_wires")
    assert not [n for n in at.number_input if n.key == "t_c3.rounding_unit"]
    next(s for s in at.selectbox if s.key == "c_c3.rounding_unit").set_value("multiple_of").run()
    next(n for n in at.number_input if n.key == "t_c3.rounding_unit").set_value(5.0).run()
    next(b for b in at.button if b.label == "Save changes").click().run()

    p = service.card("rf_round_wires").param("c3.rounding_unit")
    assert (p.comparison, p.tolerance) == ("multiple_of", 0.05)


def test_home_deletes_a_red_flag_after_confirmation(ui) -> None:
    service, _ = ui
    at = _app("home")
    delete = next(b for b in at.button if b.key == "delete_rf_funnel_account")
    assert delete.disabled

    next(c for c in at.checkbox if c.key == "sure_rf_funnel_account").check().run()
    next(b for b in at.button if b.key == "delete_rf_funnel_account").click().run()

    assert "rf_funnel_account" not in {c["id"] for c in service.cards()}
    assert not at.exception


def test_triage_asks_a_plain_question_and_never_shows_tags(ui) -> None:
    import json

    service, _ = ui
    tags = json.dumps({"primary": {"tag": "8", "p": 0.6}, "secondary": [{"tag": "2A", "p": 0.5}],
                       "reason": "x", "router": "model:test"})
    sid = service.store.run("INSERT INTO submissions(document, kind, created) VALUES ('Doc', 'text', 'now')")
    item_id = service.store.run(
        "INSERT INTO intake_items(submission_id, statement, citation, triage, reason, status, card_id, tags, created)"
        " VALUES (?, 'Payments directed by foreign agents', '', 'not_observable', 'Who directed them is not in "
        "the data.', 'question', NULL, ?, 'now')", sid, tags)

    at = _app("triage")

    text = _text(at)
    assert "Could this red flag show up" in text and "Who directed them is not in the data." in text
    for word in ("2A", "model:test", "Jev", "tag", "Visible in transactions", "Not visible in transaction data"):
        assert word not in text, word
    assert not [s for s in at.selectbox if s.key == f"triage_{item_id}"]  # no bucket picker any more
    next(b for b in at.button if b.key == f"no_{item_id}").click().run()

    item = next(i for i in service.intake_items() if i["id"] == item_id)
    assert item["status"] == "not_observable"
    assert "You left this out" in _text(_app("triage"))


# ----------------------------------------------------------------- approval refinements (R62-R66)
def _all_text(at: AppTest) -> str:
    """Everything a person can read on the page, including widget labels and options."""
    parts = [_text(at)]
    for kind in ("number_input", "radio", "checkbox", "selectbox", "text_input", "button"):
        for widget in getattr(at, kind):
            parts.append(str(widget.label))
            parts += [str(o) for o in getattr(widget, "options", []) or []]
    return "\n".join(parts)


@pytest.mark.parametrize("card", [CARD, "rf_funnel_account"])
def test_meaning_never_shows_an_hour_count_of_a_day_or_more(ui, card) -> None:
    import re

    del ui  # the fixture sets up the service
    at = _app("meaning", card=card)
    text = _all_text(at)
    hours = [float(n.replace(",", "")) for n in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*hours?\b", text)]
    assert not [h for h in hours if h >= 24], hours
    assert "counted by calendar date (monday to sunday is 7 days)" in text.lower()
    assert "counted from the exact time (monday 5 pm to the next monday 5 pm)" in text.lower()
    if card == "rf_funnel_account":
        assert "30 days" in text and "720" not in text and "168" not in text


def test_meaning_shows_the_scope_checklist_and_firm_or_roughly_in_plain_words(ui) -> None:
    at = _app("meaning", card="rf_funnel_account")

    text = _all_text(at)
    assert "Which money leaving the account counts as moving on?" in text
    assert "wires sent" in text and "card purchases" in text and "bills and rent paid online" in text
    assert "Is 80% a firm line, or roughly 80%?" in text
    assert "at least about 80% (give or take 5 points)" in text
    for code in ("WIRE_OUT", "CARD_PURCHASE", "P2P_OUT", "same_as", "scope:"):
        assert code not in text
    checked = {c.label for c in at.checkbox if c.value}
    assert checked == {"wires sent", "cash withdrawals at a teller", "ATM withdrawals",
                       "person-to-person payments sent"}


def test_meaning_asks_for_a_missing_scope_before_confirming(ui, tmp_path) -> None:
    from .test_approval_refinements import strip_answers

    service, session = ui
    service.delete_card(session, "rf_funnel_account")
    source = tmp_path / "rf_funnel_account"
    shutil.copytree(REPO / "cards" / "rf_funnel_account", source)
    strip_answers(source / "card.yaml")
    service.import_card(session, source)

    at = _app("meaning", card="rf_funnel_account")
    assert "Condition 4: which transactions count?" in _text(at)
    confirm = next(b for b in at.button if "confirm" in b.label)
    assert confirm.disabled

    next(r for r in at.radio if r.key == "ss_c4").set_value("choose").run()
    for c in at.checkbox:
        if c.key in ("sc_c4_WIRE_OUT", "sc_c4_P2P_OUT"):
            c.check()
    at.run()
    next(b for b in at.button if b.label == "Save changes").click().run()

    scope = service.card("rf_funnel_account").condition("c4").scope
    assert (scope.direction, scope.codes) == ("debit", ("WIRE_OUT", "P2P_OUT"))
    assert service.card_state("rf_funnel_account") == "draft"


def test_edge_page_warns_before_an_answer_changes_the_card(ui) -> None:
    service, _ = ui
    [question] = service.questions(CARD)
    at = _app("edge")

    next(b for b in at.button if b.key == f"yes_{question.id}").click().run()

    assert "This answer changes what the red flag means, so the check will run again." in _text(at)
    assert service.card(CARD).version == 1
    next(b for b in at.button if b.label == "Yes, change it").click().run()
    assert service.card(CARD).version == 2
    assert service.card(CARD).param("c4.max_days").semantics == "rolling_hours"


def test_edge_questions_come_before_the_examples(ui) -> None:
    at = _app("behavior")

    assert "Answer the edge questions first" in _text(at)
    assert any("Edge questions" in link.label for link in at.get("page_link"))
    home = _app()
    assert any(b.label == "Next: Edge questions" for b in home.button)


# --------------------------------------------------------------------- institution (R81, R82)
def test_institution_page_saves_a_new_version(ui) -> None:
    service, _ = ui
    at = _app("institution")

    text = _text(at)
    assert "ATM withdrawal" in text and "Person-to-person transfer out" in text
    assert "$1,000 a day per account" in text
    p2p = next(n for n in at.number_input if n.key == "limit_P2P_OUT_individual_daily")
    assert p2p.value == 2500
    p2p.set_value(3000).run()
    next(b for b in at.button if b.label == "Save changes").click().run()

    assert not at.exception, at.exception
    saved = service.institution()
    assert saved.limit("P2P_OUT", "individual").daily == 3000
    assert saved.version == 1
    assert "version 1" in _text(at)


def test_institution_page_shows_cards_a_change_would_affect(ui) -> None:
    service, _ = ui
    service.store.run("UPDATE cards SET state = 'approved' WHERE id = ?", CARD)
    at = _app("institution")
    assert next(t for t in at.toggle if t.key == "offered_PAYROLL").disabled  # always offered in v1
    next(t for t in at.toggle if t.key == "offered_CASH_DEPOSIT").set_value(False).run()

    assert not at.exception, at.exception
    text = _text(at)
    assert f"{CARD} could no longer run here" in text and "cash deposits at a teller" in text


def test_home_shows_the_institution_step_until_confirmed(ui) -> None:
    service, _ = ui
    service.store.set_setting("institution_confirmed", False)
    at = _app()
    assert "Step 1: set up your institution" in _text(at)
    at = _app("check", card="rf_funnel_account")
    assert "Set up the institution first" in _text(at)

    at = _app("institution")
    next(b for b in at.button if b.label == "Use these settings").click().run()
    assert service.institution_confirmed()
    assert "Step 1: set up your institution" not in _text(_app())


def test_meaning_warns_when_a_range_runs_past_a_limit(ui) -> None:
    from redflag_sim.world.institution import Profile, save_profile

    service, _ = ui
    data = Profile.default().to_dict()
    data["limits"]["CASH_DEPOSIT"] = {"individual": {"per_transaction": 5000}, "business": {"per_transaction": 5000}}
    save_profile(Profile.from_dict(data), service.paths.institution)
    at = _app("meaning", card="rf_funnel_account")
    text = _text(at)
    assert "Episodes at this institution will avoid those amounts" in text
    assert "narrow" not in text.lower()


@pytest.mark.parametrize("page", ["home", "meaning"])
def test_a_corrupt_profile_points_to_the_institution_page(ui, page) -> None:
    service, _ = ui
    service.paths.institution.parent.mkdir(parents=True, exist_ok=True)
    service.paths.institution.write_text("limits: {ATM_WITHDRAWAL: {trust: {daily: 5}}}\n")
    at = _app(page, card="rf_funnel_account")
    assert "can't be read" in _text(at)
    assert any("institution" in link.label.lower() for link in at.get("page_link"))
