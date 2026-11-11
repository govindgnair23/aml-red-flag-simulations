import streamlit as st

from redflag_sim.app import jobs
from redflag_sim.app.ui.common import act, require_session, service
from redflag_sim.intake.routing import QUESTION

session = require_session()
st.title("Triage")
st.write(
    "**What you are deciding:** whether each red flag can be tested with bank data. Red flags that can be "
    "tested get a draft card. A red flag is left out only when the AI is confident the data cannot show it; "
    "when it is unsure, you are asked. **What happens next:** check each draft card's meaning. If you disagree "
    "with a decision, change it here and the AI drafts a card for the part of the red flag the data can show."
)
items = service().intake_items()
if not items:
    st.info("Nothing to triage yet. Add red flags first.")
OBSERVABLE = ("transactions", "profile")


@st.fragment(run_every="3s")
def _item(item: dict) -> None:
    item = next((i for i in service().intake_items() if i["id"] == item["id"]), None)  # fresh on every refresh
    if item is None:  # removed meanwhile
        return
    job = service().item_job(item["id"])
    running = job is not None and job["state"] in jobs.ACTIVE
    key = item["id"]
    with st.container(border=True):
        st.markdown(f"**{item['statement']}**")
        st.caption(item["citation"] or "")
        left_out = item["override"] == "not_observable" or (item["status"] == "not_observable" and not item["override"])
        if running:
            st.info("Drafting a card for the part of this red flag the data can show…")
        elif left_out:
            who = "You left this out" if item["override"] == "not_observable" else "Left out"
            st.write(f"{who}: the bank data used for testing cannot show it.")
            st.caption(f"Why: {item['reason']}")
            if item["card_id"]:
                st.caption("To bring it back, remove it below and add the red flag again.")
            elif st.button("It can be tested: draft a card", key=f"override_{key}"):
                act(service().override_triage, session, key, "transactions")
                st.rerun()
        elif item["card_id"]:
            st.success(f"Draft card ready: `{item['card_id']}`. {item['reason']}")
        elif item["status"] == "question":
            st.info(f"**Question:** {QUESTION}")
            st.caption(f"Why we ask: {item['reason']}")
            yes, no = st.columns(2)
            if yes.button("Yes, draft a card", key=f"yes_{key}"):
                act(service().answer_triage_question, session, key, True)
                st.rerun()
            if no.button("No, leave it out", key=f"no_{key}"):
                act(service().answer_triage_question, session, key, False)
                st.rerun()
        elif item["override"] in OBSERVABLE:
            failure = job["error"] if job is not None and job["state"] == "failed" else item["reason"]
            st.warning(f"The AI could not draft a card yet: {failure}")
            if st.button("Try again", key=f"retry_{key}"):
                act(service().override_triage, session, key, item["override"])
                st.rerun()
        else:
            st.caption(f"Why: {item['reason']}")
        if not running:
            if item["card_id"] and not left_out and st.button("Leave this red flag out", key=f"exclude_{key}"):
                act(service().override_triage, session, key, "not_observable")
                st.rerun()
            with st.expander("Remove this red flag"):
                st.caption("Removes it from this list, together with its draft card and any checks and answers.")
                sure = st.checkbox("Yes, remove it", key=f"sure_item_{key}")
                if st.button("Remove", key=f"remove_{key}", disabled=not sure):
                    act(service().delete_intake_item, session, key)
                    st.rerun()

for item in items:
    _item(item)

if any(i["card_id"] for i in service().intake_items()):
    st.page_link("pages/meaning.py", label="Next: check the meaning", icon="➡️")
elif items:
    st.info("No draft cards yet. Answer any questions above, or say a red flag can be tested, then wait for "
            "its draft.")
