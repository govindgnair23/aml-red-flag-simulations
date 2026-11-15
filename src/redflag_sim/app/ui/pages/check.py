import streamlit as st

from redflag_sim.app.ui.common import (
    act,
    card_picker,
    job_status,
    require_session,
    service,
    wrong_step,
)
from redflag_sim.cards import rule_warnings

session = require_session()
st.title("Run the check")
st.write(
    "**What you are deciding:** whether to start the automatic check. The system writes example cases and a "
    "detector, then tests the detector on dozens of variations around every number in the sentence and on "
    "ordinary bank activity. **What happens next:** you review a few examples and answer any edge questions."
)
if not service().institution_confirmed():
    st.warning("Set up the institution first: checks start once you have confirmed its settings.")
    st.page_link("pages/institution.py", label="Set up your institution", icon="🏦")
    st.stop()
card_id = card_picker()
if card_id is None or wrong_step(card_id, ("meaning_approved", "needs_attention")):
    st.stop()
st.info(service().estimate_stage_a(card_id).describe())
missing = service().unanswered(card_id)
if missing:
    st.warning("Before you run the check, answer these on Meaning: " + " ".join(missing))
    st.page_link("pages/meaning.py", label="Answer them on Meaning", icon="📝")
for _, warning in rule_warnings(service().card(card_id)):
    st.warning(f"Before you run the check: {warning}")
    st.page_link("pages/meaning.py", label="Fix it on Meaning", icon="📝")
if service().card_state(card_id) == "needs_attention":
    st.warning("**The last check did not pass.** What went wrong:")
    for line in service().check_problems(card_id):
        st.write(f"- {line}")
    st.write(
        "**What you can do:** if a case above should get the result the card says, run the check again (the AI "
        "writes the detector anew). If the card's result is wrong for that case, change the number or what the "
        "red flag means on **Meaning**, then run the check."
    )
    cols = st.columns(2)
    cols[0].page_link("pages/meaning.py", label="Change the meaning", icon="📝")
    cols[1].page_link("pages/technical.py", label="See the technical details", icon="🛠️")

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
    state = service().card_state(card_id)
    record = service().job(job) if job else None
    if record is not None and record["state"] == "done" and state == "needs_attention":
        if st.session_state.get("check_shown") != job:  # show the new result once, at the top
            st.session_state["check_shown"] = job
            st.rerun()
    else:
        job_status(job)
    if state == "behavior_review":
        st.page_link("pages/behavior.py", label="Next: review examples", icon="➡️")


_progress()
