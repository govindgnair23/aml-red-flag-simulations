import streamlit as st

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
    "**What happens next:** your answer becomes part of the card (a new version, checked again). If you are not "
    "sure, you can leave the case out of the generated test data instead; either choice is recorded."
)
card_id = card_picker()
if card_id is None or wrong_step(card_id, ("behavior_review",)):
    st.stop()
questions = service().questions(card_id)
if not questions:
    st.success("There are no edge questions for this red flag.")
answers = service().latest_answers(card_id, "edge")
for question in questions:
    with st.container(border=True):
        st.write(question.text)
        if answers.get(question.id):
            st.caption(f"Your answer: {answers[question.id].replace('_', ' ')}")
        cols = st.columns(4)
        if cols[0].button("Yes, it counts", key=f"y_{question.id}"):
            act(service().answer_edge, session, card_id, question.id, "yes", success="Saved; run the check again.")
        if cols[1].button("No, it does not", key=f"n_{question.id}"):
            act(service().answer_edge, session, card_id, question.id, "no", success="Saved; run the check again.")
        if cols[2].button("Not sure", key=f"u_{question.id}"):
            act(service().answer_edge, session, card_id, question.id, "not_sure")
        if cols[3].button("Leave this case out", key=f"x_{question.id}"):
            act(service().exclude_edge, session, card_id, question.id, success="Recorded.")
st.page_link("pages/approve.py", label="Next: approve", icon="➡️")
