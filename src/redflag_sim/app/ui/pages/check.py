import streamlit as st

from redflag_sim.app.ui.common import (
    act,
    card_picker,
    job_status,
    require_session,
    service,
    wrong_step,
)

session = require_session()
st.title("Run the check")
st.write(
    "**What you are deciding:** whether to start the automatic check. The system writes example cases and a "
    "detector, then tests the detector on dozens of variations around every number in the sentence and on "
    "ordinary bank activity. **What happens next:** you review a few examples and answer any edge questions."
)
card_id = card_picker()
if card_id is None or wrong_step(card_id, ("meaning_approved", "needs_attention")):
    st.stop()
st.info(service().estimate_stage_a(card_id).describe())
if service().card_state(card_id) == "needs_attention":
    summary = service().stage_a_summary(card_id) or {}
    st.warning("The last check did not pass. You can run it again, or change the meaning first.")
    for problem in summary.get("example_problems", [])[:5]:
        st.caption(problem)

active = service().store.one(
    "SELECT id FROM jobs WHERE card_id = ? AND state IN ('queued', 'running') ORDER BY id LIMIT 1", card_id
)
if active is None and st.button("Run the check", type="primary"):
    job = act(service().start_stage_a, session, card_id)
    if job:
        st.session_state["check_job"] = job
        st.rerun()


@st.fragment(run_every="3s")
def _progress() -> None:
    job = active["id"] if active else st.session_state.get("check_job")
    job_status(job)
    if service().card_state(card_id) == "behavior_review":
        st.page_link("pages/behavior.py", label="Next: review examples", icon="➡️")


_progress()
