import pandas as pd
import streamlit as st

from redflag_sim.app.ui.common import card_picker, require_session, service

require_session()
st.title("Technical details")
st.write("For specialists and model-risk reviewers. You do not need this page to approve a red flag.")
card_id = card_picker()
if card_id is None:
    st.stop()
summary = service().stage_a_summary(card_id)
if not summary:
    st.info("No check has run on this version yet.")
    st.stop()
st.write(f"Model: `{summary.get('model')}`; detector attempts: {summary.get('attempts')}")
with st.expander("Variant sweep"):
    st.dataframe(pd.DataFrame(summary.get("sweep_rows", [])), hide_index=True, use_container_width=True)
with st.expander("Checks"):
    for check in summary.get("checks", []):
        st.write(f"- {check['name']}: {'pass' if check['passed'] else 'fail'}; {'; '.join(check['findings'])}")
with st.expander("Detector (SQL)"):
    st.code(service().detector_sql(card_id), language="sql")
