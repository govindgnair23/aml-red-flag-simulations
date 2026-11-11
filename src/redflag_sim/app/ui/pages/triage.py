import streamlit as st

from redflag_sim.app import jobs
from redflag_sim.app.ui.common import TRIAGE_WORDS, act, require_session, service

session = require_session()
st.title("Triage")
st.write(
    "**What you are deciding:** whether each red flag can be tested with transaction data. The AI's decision "
    "and its reason are shown. **What happens next:** red flags that can be tested get a draft card; check its "
    "meaning next. If you disagree with a decision, change it here and the AI drafts a card for the part of the "
    "red flag the data can show."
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
    decided = item["override"] or item["triage"]
    with st.container(border=True):
        st.markdown(f"**{item['statement']}**")
        st.caption(item["citation"] or "")
        who = "Your decision" if item["override"] else "Decision"
        st.write(f"{who}: **{TRIAGE_WORDS.get(decided, decided)}**.")
        if item["card_id"]:
            st.success(f"Draft card ready: `{item['card_id']}`. {item['reason']}")
        elif running:
            st.info("Drafting a card for the part of this red flag the data can show…")
        elif item["override"] in OBSERVABLE:
            failure = job["error"] if job is not None and job["state"] == "failed" else item["reason"]
            st.warning(f"The AI could not draft a card yet: {failure}")
            if st.button("Try again", key=f"retry_{item['id']}"):
                act(service().override_triage, session, item["id"], item["override"])
                st.rerun()
        else:
            st.caption(f"Why: {item['reason']}")
        if not running:
            options = list(TRIAGE_WORDS)
            choice = st.selectbox("Change the decision", options, index=options.index(decided),
                                  format_func=TRIAGE_WORDS.get, key=f"triage_{item['id']}")
            if choice != decided and st.button("Save decision", key=f"override_{item['id']}"):
                act(service().override_triage, session, item["id"], choice)
                st.rerun()
            with st.expander("Remove this red flag"):
                st.caption("Removes it from this list, together with its draft card and any checks and answers.")
                sure = st.checkbox("Yes, remove it", key=f"sure_item_{item['id']}")
                if st.button("Remove", key=f"remove_{item['id']}", disabled=not sure):
                    act(service().delete_intake_item, session, item["id"])
                    st.rerun()


for item in items:
    _item(item)

if any(i["card_id"] for i in service().intake_items()):
    st.page_link("pages/meaning.py", label="Next: check the meaning", icon="➡️")
elif items:
    st.info("No draft cards yet. Change a decision above if a red flag can be tested, then wait for its draft.")
