import streamlit as st

from redflag_sim.app.downloads import download_filename
from redflag_sim.app.service import FINISHED
from redflag_sim.app.ui.common import require_session, service
from redflag_sim.stage_b.ground_truth import plain_name

ANSWER_CONFIRM = ("I understand this file shows which customers have which red flags. Loading it into the system "
                  "being tested would make the test meaningless.")

session = require_session()
st.title("Results")
st.write(
    "**What you are deciding:** which file goes where. The test only means something if the system you are "
    "testing never sees the answer key. **What happens next:** load the monitoring data into your monitoring "
    "system (or give the investigator pack to an investigator), then compare what it found with the answer key."
)
finished = [r for r in service().runs() if r["status"] in FINISHED]
if not finished:
    st.info("No finished runs yet. Start one on **Create test data**.")
    st.page_link("pages/runs.py", label="Create test data", icon="🧪")
    st.stop()

ids = [r["run_id"] for r in finished]
current = st.session_state.get("run_id")
by_id = {r["run_id"]: r for r in finished}
run_id = st.selectbox("Run", ids, index=ids.index(current) if current in ids else 0,
                      format_func=lambda i: f"{i} (started {by_id[i]['created']})")
st.session_state["run_id"] = run_id
row = by_id[run_id]
summary = row["summary"]

st.subheader("What this run made")
planned = summary.get("planned") or row["spec"]["n_episodes"]
st.write(f"**{summary.get('accepted', 0)} of {planned}** planned episodes were made.")
for title, key in (("What was relaxed, and why", "relaxations"),
                   ("Episodes that could not be made", "quarantined"),
                   ("Red flags present in an episode but not scored", "masked")):
    if summary.get(key):
        st.markdown(f"**{title}**")
        st.markdown("\n".join(f"- {line}" for line in summary[key]))
if summary.get("needs_review"):
    st.warning("These red flags failed in several episodes. Their card or detector may need another look:")
    for flag_id in summary["needs_review"]:
        st.page_link("pages/approve.py", label=f"Review {plain_name(flag_id)} on Approve", icon="✅")

st.subheader("Downloads")
st.download_button("Data for your monitoring system", data=lambda: service().run_download(
    session, run_id, "monitoring")[1], file_name=download_filename(run_id, "monitoring"), mime="application/zip",
    on_click="ignore", key=f"monitoring_{run_id}")
st.caption("For the transaction monitoring system you are testing: the customers, accounts, transactions and "
           "branches, plus a data dictionary. It says nothing about which red flags are where.")
st.download_button("Investigator test pack", data=lambda: service().run_download(
    session, run_id, "investigator")[1], file_name=download_filename(run_id, "investigator"),
    mime="application/zip", on_click="ignore", key=f"investigator_{run_id}")
st.caption("For an investigator (a person or an AI): each episode's customers with a few ordinary ones, and the "
           "list of candidate red flags to choose from.")
st.markdown("**Answer key — keep private**")
st.caption("For you, to score the system afterwards. Never load it into the system being tested.")
if st.checkbox(ANSWER_CONFIRM, key=f"confirm_answer_{run_id}"):
    st.download_button("Answer key — keep private", data=lambda: service().run_download(
        session, run_id, "answer", confirmed=True)[1], file_name=download_filename(run_id, "answer"),
        mime="application/zip", on_click="ignore", key=f"answer_{run_id}")

st.subheader("How to score your system")
st.write(
    "Inside the answer key, `answer/HOW_TO_EVALUATE.md` explains how to compare your alerts (or an "
    "investigator's answers) with `answer/ground_truth.csv`: which customers and dates count as finding each "
    "red flag, and which red flags are present but not scored."
)
with st.expander("The full run report"):
    st.markdown(service().run_report(run_id))
