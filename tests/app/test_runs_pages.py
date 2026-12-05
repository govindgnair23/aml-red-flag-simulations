"""The "Create test data" and "Results" pages with AppTest (no model calls, no pipeline)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from redflag_sim.app import jobs
from redflag_sim.app.ui import common
from redflag_sim.segments import checks

from .conftest import HEADERS, TOKEN
from .test_runs_service import (
    FLAGS,
    approve_directly,
    fake_finished_run,
    make_runs_service,
)

HOME = Path(common.__file__).with_name("Home.py")
RETAIL = "retail_salaried"


@pytest.fixture
def ui(tmp_path, monkeypatch):
    monkeypatch.setattr(checks, "check_segments", lambda *args, **kwargs: [])  # no clashes, no detectors run
    service = make_runs_service(tmp_path / "home")
    for flag in FLAGS:
        approve_directly(service, flag)
    session = service.open_session(TOKEN, HEADERS)
    service.approve_segment(session, RETAIL)
    jobs.run_pending(service)
    monkeypatch.setattr(common, "SERVICE_OVERRIDE", service)
    monkeypatch.setattr(common, "HEADERS_OVERRIDE", HEADERS)
    return service, session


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
    parts = [e.value for kind in ("markdown", "caption", "info", "warning", "success", "error", "title", "subheader")
             for e in getattr(at, kind)]
    return "\n".join(str(p) for p in parts)


def _downloads(at: AppTest) -> list[str]:
    return [d.proto.label for d in at.get("download_button")]


def test_the_form_shows_the_estimate_before_start_and_offers_runnable_cards_by_plain_name(ui):
    at = _app("runs")
    text = _text(at)
    assert "Expected time" in text and "unknown (set prices in Settings)" in text
    assert any(b.label == "Start the run" for b in at.button)
    flags = next(m for m in at.multiselect if m.label == "Red flags to include")
    assert set(flags.options) == {"Cash structuring", "Funnel account"}


def test_a_card_that_cant_run_is_listed_with_its_reason(ui):
    service, _ = ui
    detector = service.paths.card_dir(FLAGS[1]) / "detector.sql"
    detector.write_text(detector.read_text() + "\n-- edited\n")
    at = _app("runs")
    flags = next(m for m in at.multiselect if m.label == "Red flags to include")
    assert flags.options == ["Cash structuring"]
    assert "Funnel account" in _text(at) and "changed since it was approved" in _text(at)


def test_starting_a_run_queues_it_and_shows_its_progress(ui):
    service, _ = ui
    at = _app("runs")
    next(m for m in at.multiselect if m.label == "Red flags to include").select("Cash structuring").run()
    next(b for b in at.button if b.label == "Start the run").click().run()
    assert not at.exception, at.exception
    [run] = service.runs()
    assert run["status"] == "queued"
    assert "waiting for the worker" in _text(at)
    assert not any(b.label == "Start the run" for b in at.button)


def test_a_refused_start_is_shown_as_a_message(ui):
    at = _app("runs")
    next(b for b in at.button if b.label == "Start the run").click().run()
    assert "Choose at least one red flag" in _text(at)


def test_a_stopped_run_shows_resume(ui):
    service, session = ui
    run_id = service.start_run(session, flag_ids=[FLAGS[0]], n_episodes=2,
                               period_start=date(2024, 7, 1), period_end=date(2025, 6, 30), segment_ids=[RETAIL])
    service.store.run("UPDATE jobs SET state = 'failed', error = ? WHERE id = ?", jobs.CRASH_MESSAGE,
                      service.run(run_id)["job_id"])
    at = _app("runs")
    assert "resume to finish the rest" in _text(at)
    resume = next(b for b in at.button if b.label == "Resume")
    resume.click().run()
    assert service.run(run_id)["status"] == "queued"


def test_the_answer_key_download_appears_only_once_the_box_is_ticked(ui):
    service, _ = ui
    run_id = fake_finished_run(service)
    at = _app("results", run_id=run_id)
    labels = _downloads(at)
    assert any("monitoring system" in label for label in labels)
    assert any("Investigator" in label for label in labels)
    assert not any("Answer key" in label for label in labels)
    assert "HOW_TO_EVALUATE.md" in _text(at)
    next(c for c in at.checkbox if "answer key" in c.label.lower() or "red flags" in c.label).check().run()
    assert any("Answer key" in label for label in _downloads(at))


def test_a_card_flagged_for_review_links_to_its_approve_page(ui):
    service, _ = ui
    run_id = fake_finished_run(service)
    summary = {"accepted": 1, "planned": 2, "relaxations": ["Settings range widened: x"],
               "quarantined": ["episode_002 (rf_funnel_account): quarantined. The detector disagreed."],
               "masked": [], "needs_review": [FLAGS[1]], "problems": [], "message": ""}
    service.store.run("UPDATE runs SET status = 'short', summary = ? WHERE run_id = ?", json.dumps(summary), run_id)
    at = _app("results", run_id=run_id)
    text = _text(at)
    assert "1 of 2" in text and "Settings range widened" in text and "The detector disagreed" in text
    assert any("Funnel account" in link.label for link in at.get("page_link"))


def test_results_without_a_finished_run_says_so(ui):
    at = _app("results")
    assert "No finished runs yet" in _text(at)
    assert not _downloads(at)


def test_the_navigation_lists_both_pages_after_approve():
    source = HOME.read_text()
    assert source.index('"pages/approve.py"') < source.index('"pages/runs.py"') < source.index('"pages/results.py"')
