import streamlit as st

from redflag_sim.app.ui.common import act, job_status, require_session, service

session = require_session()
st.title("Add red flags")
st.write(
    "**What you are doing:** giving the system the red flags to work on. Paste text from an alert or advisory, "
    "or upload the PDF. **What happens next:** an AI reads it, splits it into separate red flags and drafts a "
    "card for each one that can be seen in transaction data. You check every draft before anything is used."
)
st.caption(
    "Example of what to paste: *“Multiple cash deposits, each below $10,000, made at branches in different "
    "states, followed by wire transfers out of the account within days.”*"
)
st.caption("The text stays on this computer except for what is sent to the AI model you chose in Settings.")

estimate = service().estimate_intake()
tab_text, tab_pdf = st.tabs(["Paste text", "Upload a PDF"])
with tab_text:
    text = st.text_area("Red flag text", height=220, key="paste_text")
    name = st.text_input("Where is it from? (for citations)", value="Pasted text", key="paste_name")
    st.caption(estimate.describe() + " (for about 5 red flags)")
    if st.button("Read this text", type="primary"):
        job = act(service().submit_text, session, text, document=name)
        if job:
            st.session_state["intake_job"] = job
with tab_pdf:
    upload = st.file_uploader("Advisory (PDF)", type=["pdf"])
    st.caption(estimate.describe() + " (for about 5 red flags)")
    if upload is not None and st.button("Read this PDF", type="primary"):
        job = act(service().submit_pdf, session, upload.name, upload.getvalue())
        if job:
            st.session_state["intake_job"] = job


@st.fragment(run_every="3s")
def _progress() -> None:
    job_status(st.session_state.get("intake_job"))
    job = service().job(st.session_state["intake_job"]) if st.session_state.get("intake_job") else None
    if job and job["state"] == "done":
        st.page_link("pages/triage.py", label="See the results on Triage", icon="➡️")


_progress()
