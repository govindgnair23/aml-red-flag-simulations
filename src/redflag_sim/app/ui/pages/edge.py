import streamlit as st

from redflag_sim.app.service import CHANGE_WARNING
from redflag_sim.app.ui.common import (
    act,
    card_picker,
    require_session,
    service,
    wrong_step,
)

session = require_session()
st.title("Edge questions")
st.write(
    "**What you are deciding:** cases right at the edge of the red flag that its wording does not settle. "
    "Answer these first: an answer can change what the red flag means, and then the check runs again before you "
    "review the examples. **What happens next:** you are told before an answer changes the card. If you are not "
    "sure, you can leave the case out of the generated test data instead; either choice is recorded."
)
card_id = card_picker()
if card_id is None or wrong_step(card_id, ("behavior_review",)):
    st.stop()
questions = service().questions(card_id)
if not questions:
    st.success("There are no edge questions for this red flag.")
answers = service().latest_answers(card_id, "edge")
LABELS = {"yes": "Yes, it counts", "no": "No, it does not", "not_sure": "Not sure", "excluded": "Leave this case out"}
pending_key = "edge_pending"
for question in questions:
    with st.container(border=True):
        st.write(question.text)
        if answers.get(question.id):
            st.caption(f"Your answer: {answers[question.id].replace('_', ' ')}")
        pending = st.session_state.get(pending_key)
        if pending and pending[0] == question.id:
            # R65: say so before an answer changes the card, and only then apply it.
            st.warning(f"{CHANGE_WARNING} Your answer: {LABELS[pending[1]]}.")
            cols = st.columns(2)
            if cols[0].button("Yes, change it", type="primary", key=f"ok_{question.id}"):
                st.session_state.pop(pending_key)
                if pending[1] == "excluded":
                    act(service().exclude_edge, session, card_id, question.id, confirm_change=True,
                        success="Saved; run the check again.")
                else:
                    act(service().answer_edge, session, card_id, question.id, pending[1], confirm_change=True,
                        success="Saved; run the check again.")
                st.rerun()
            if cols[1].button("Cancel", key=f"cancel_{question.id}"):
                st.session_state.pop(pending_key)
                st.rerun()
            continue
        cols = st.columns(4)
        for col, answer in zip(cols, LABELS, strict=True):
            if not col.button(LABELS[answer], key=f"{answer}_{question.id}"):
                continue
            if service().edge_answer_changes_card(card_id, question.id, answer):
                st.session_state[pending_key] = (question.id, answer)
                st.rerun()
            elif answer == "excluded":
                act(service().exclude_edge, session, card_id, question.id, success="Recorded.")
            else:
                act(service().answer_edge, session, card_id, question.id, answer, success="Recorded.")
if not service().unresolved_questions(card_id):
    st.page_link("pages/behavior.py", label="Next: review examples", icon="➡️")
