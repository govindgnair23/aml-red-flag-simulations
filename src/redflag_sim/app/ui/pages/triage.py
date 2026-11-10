import streamlit as st

from redflag_sim.app.ui.common import TRIAGE_WORDS, act, require_session, service

session = require_session()
st.title("Triage")
st.write(
    "**What you are deciding:** whether each red flag can be tested with transaction data. The AI's decision "
    "and its reason are shown. **What happens next:** red flags that can be tested get a draft card; check its "
    "meaning next. If you disagree with a decision, change it here."
)
items = service().intake_items()
if not items:
    st.info("Nothing to triage yet. Add red flags first.")
for item in items:
    decided = item["override"] or item["triage"]
    with st.container(border=True):
        st.markdown(f"**{item['statement']}**")
        st.caption(item["citation"] or "")
        st.write(f"Decision: **{TRIAGE_WORDS.get(decided, decided)}**. {item['reason']}")
        if item["card_id"]:
            st.write(f"Draft card: `{item['card_id']}`")
        options = list(TRIAGE_WORDS)
        choice = st.selectbox("Change the decision", options, index=options.index(decided),
                              format_func=TRIAGE_WORDS.get, key=f"triage_{item['id']}")
        if choice != decided and st.button("Save decision", key=f"override_{item['id']}"):
            job = act(service().override_triage, session, item["id"], choice, success="Saved.")
            if job:
                st.info("A draft card is being written for it.")
st.page_link("pages/meaning.py", label="Next: check the meaning", icon="➡️")
