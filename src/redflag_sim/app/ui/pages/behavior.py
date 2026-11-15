import pandas as pd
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
st.title("Review examples")
st.write(
    "**What you are deciding:** for each example, whether the result is what you expect. The highlighted "
    "transactions are the ones that decided it. **What happens next:** if you disagree, you say which part is "
    "wrong and the card is changed and checked again. When every example is agreed, you can approve."
)
card_id = card_picker()
if card_id is None or wrong_step(card_id, ("behavior_review",)):
    st.stop()
card = service().card(card_id)
if service().unresolved_questions(card_id):
    st.warning(
        "Answer the edge questions first. An answer there can change what the red flag means; the check then runs "
        "again and only new or changed examples need your answer."
    )
    st.page_link("pages/edge.py", label="Go to Edge questions", icon="❓")
answered = service().latest_answers(card_id, "scenario")
words = {"agree": "Agree", "disagree": "Disagree", "not_sure": "Not sure"}

for scenario in service().scenarios(card_id):
    with st.container(border=True):
        badge = "🚩 Flagged" if scenario.verdict == "Flagged" else "⚪ Not flagged"
        st.markdown(f"**{badge}**: {scenario.story}")
        if scenario.reason:
            st.caption(scenario.reason)
        rows = pd.DataFrame([{
            "Deciding": "★" if r.txn_id in scenario.deciding_ids else "",
            "When": r.when, "Account": r.account, "What": r.what, "In/out": r.direction,
            "Amount": r.amount, "Where": r.where,
        } for r in scenario.rows])
        st.dataframe(
            rows.style.apply(lambda row: ["background-color: #fff3b0" if row["Deciding"] else "" for _ in row], axis=1),
            hide_index=True, width="stretch",
        )
        current = answered.get(scenario.id)
        if current:
            st.caption(f"Your answer: {words[current]}")
        choice = st.radio("Is this right?", list(words), format_func=words.get, horizontal=True,
                          index=list(words).index(current) if current in words else None, key=f"a_{scenario.id}")
        if choice == "disagree":
            # The main example cannot simply be reversed: only a number (or the meaning) can change.
            parts = ["verdict", "parameter"] if scenario.settings else ["parameter"]
            part = st.radio("What is wrong?", parts, horizontal=True, key=f"p_{scenario.id}",
                            format_func={"verdict": "This should get the opposite result",
                                         "parameter": "One of the numbers is wrong"}.get)
            ref = value = None
            if part == "parameter":
                refs = scenario.params or tuple(card.param_refs())
                ref = st.selectbox("Which number", refs, key=f"r_{scenario.id}")
                value = st.number_input("Its correct value", value=float(card.param(ref).value), key=f"n_{scenario.id}")
                if card.param(ref).unit in ("count", "days"):
                    value = int(value)
            st.warning(CHANGE_WARNING)
            if st.button("Save answer", key=f"save_{scenario.id}"):
                act(service().answer_scenario, session, card_id, scenario.id, "disagree", wrong_part=part, ref=ref,
                    value=value, success="Saved. The card changed, so it needs a new check.")
                st.rerun()
        elif choice is not None and choice != current and st.button("Save answer", key=f"save_{scenario.id}"):
            act(service().answer_scenario, session, card_id, scenario.id, choice)
            st.rerun()

st.page_link("pages/approve.py", label="Next: approve", icon="➡️")
