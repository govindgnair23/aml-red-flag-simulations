from datetime import datetime

import streamlit as st

from redflag_sim.app.service import (
    FINISHED,
    MAX_EPISODES,
    MIN_PERIOD_MONTHS,
    RESUMABLE,
    RUN_ACTIVE,
    AppError,
    NeedsWidening,
    default_period,
)
from redflag_sim.app.ui import widening
from redflag_sim.app.ui.common import (
    act,
    institution_problem,
    job_status,
    require_session,
    service,
)
from redflag_sim.stage_b.ground_truth import plain_name

SEGMENT_LABEL = "Customer segments to draw customers from"
RUN_WORDS = {
    "queued": "Waiting to start",
    "running": "Running",
    "complete": "Complete",
    "short": "Finished, with fewer episodes than planned",
    "failed": "Failed",
    "stopped": "Stopped",
}

session = require_session()
st.title("Create test data")
st.write(
    "**What you are deciding:** which approved red flags to plant in a set of test customers, which approved "
    "customer segments the customers come from, how many episodes (customer stories) to make, and over which "
    "period. **What happens next:** the system writes "
    "each episode, checks that every planted red flag is really there, adds ordinary customers around them, "
    "and gives you three separate downloads on **Results**: data for your monitoring system, a pack for an "
    "investigator, and a private answer key."
)
if institution_problem():
    st.stop()
if not service().institution_confirmed():
    st.warning("Set up the institution first: test data is built for your institution's settings.")
    st.page_link("pages/institution.py", label="Set up your institution", icon="🏦")
    st.stop()


runs = service().runs()
active = next((r for r in runs if r["status"] in RUN_ACTIVE and r["job_id"] is not None), None)

if active is None:
    runnable = service().runnable_cards()
    labels: dict[str, str] = {}
    for c in runnable:
        name = plain_name(c.card_id)
        labels[name if name not in labels else f"{name} ({c.card_id})"] = c.card_id
    usable = set(labels.values())
    unavailable = service().unrunnable_cards()
    left_out = [r["id"] for r in service().store.all("SELECT id FROM cards WHERE state = 'approved' ORDER BY id")
                if r["id"] not in usable]
    if not labels and not left_out:
        st.info("There are no approved red flags yet. Approve at least one first.")
        st.page_link("pages/approve.py", label="Go to Approve", icon="✅")
        st.stop()
    chosen = st.multiselect("Red flags to include", list(labels), placeholder="Choose one or more red flags")
    for flag_id in left_out:
        reason = (" ".join(unavailable[flag_id]) if flag_id in unavailable
                  else "It changed since it was approved; check and approve it again.")
        st.caption(f"Can't be used: **{plain_name(flag_id)}**. {reason}")
    segment_names: dict[str, str] = {}
    for t in service().approved_segments():
        segment_names[t.name if t.name not in segment_names else f"{t.name} ({len(segment_names) + 1})"] = \
            t.segment_id
    if segment_names:
        chosen_segments = st.multiselect(
            SEGMENT_LABEL, list(segment_names), default=list(segment_names),
            placeholder="Choose one or more customer segments",
            help="Episode customers and the ordinary customers around them both come from these segments, so "
                 "each red flag sits among its peers. Only approved segments are listed.")
    else:
        chosen_segments = []
        st.warning("Approve at least one customer segment first: test customers are drawn from approved segments.")
    st.page_link("pages/segments.py", label="Review or add customer segments", icon="👥")
    n_episodes = st.number_input("How many episodes", min_value=1, max_value=MAX_EPISODES, value=10, step=1,
                                 help=f"At most {MAX_EPISODES} per run. Each episode is one customer story.")
    period = st.date_input("Test period", value=default_period(datetime.now().astimezone().date()),
                           help="The months the test transactions fall in. Each episode starts with six months "
                                "of ordinary activity, then its red flag, so choose at least "
                                f"{MIN_PERIOD_MONTHS} months. By default, the twelve full months before today.")
    max_flags = st.number_input("At most how many red flags one episode may have", min_value=1, max_value=3,
                                value=2, step=1)
    st.caption("Some episodes combine red flags on one customer or on linked customers, as real cases often do; "
               "1 keeps every episode to a single red flag.")
    st.info(service().estimate_run(int(n_episodes)).describe())
    complete_period = isinstance(period, tuple | list) and len(period) == 2
    if not complete_period:
        st.warning("Choose both the first and the last day of the test period.")
    flag_ids = [labels[name] for name in chosen]
    segment_ids = [segment_names[name] for name in chosen_segments]
    left = widening.left_out(flag_ids, segment_ids)
    if segment_names and st.button("Start the run", type="primary", disabled=not complete_period):
        try:
            run_id = service().start_run(session, flag_ids=flag_ids, n_episodes=int(n_episodes),
                                         period_start=period[0], period_end=period[1], max_flags=int(max_flags),
                                         segment_ids=segment_ids, left_out=left)
        except NeedsWidening as exc:
            widening.remember(exc.offers)
        except AppError as exc:
            st.error(str(exc))
        else:
            widening.forget()
            st.session_state["run_id"] = run_id
            st.rerun()
    widening.show(session, flag_ids, segment_ids)
else:
    st.subheader("Run in progress")
    st.write(f"**{active['run_id']}**, {active['spec']['n_episodes']} episode(s). One run at a time; the form "
             "comes back when it finishes. You can close this page: the run carries on.")

    @st.fragment(run_every="3s")
    def _progress() -> None:
        row = service().run(active["run_id"])
        if row["status"] not in RUN_ACTIVE:
            st.rerun()  # finished: show the form and the outcome
        job_status(row["job_id"])

    _progress()

st.subheader("Earlier runs")
if not runs:
    st.caption("None yet.")
for r in runs:
    if active is not None and r["run_id"] == active["run_id"]:
        continue
    cols = st.columns([3, 3, 2])
    cols[0].markdown(f"**{r['run_id']}**")
    cols[0].caption(f"Started {r['created']}; {r['spec']['n_episodes']} episode(s)")
    words = RUN_WORDS.get(r["status"], r["status"])
    summary = r["summary"]
    if summary.get("planned"):
        words += f": {summary.get('accepted', 0)} of {summary['planned']} episodes"
    cols[1].write(words)
    if r["message"] and r["status"] in RESUMABLE:
        cols[1].caption(r["message"])
    resumable = r["status"] in RESUMABLE and r["job_id"] is not None and summary.get("resumable", True)
    if (resumable and cols[2].button("Resume", key=f"resume_{r['run_id']}")
            and act(service().resume_run, session, r["run_id"])):
        st.rerun()
    if r["status"] in FINISHED and cols[2].button("See the results", key=f"results_{r['run_id']}"):
        st.session_state["run_id"] = r["run_id"]
        st.switch_page("pages/results.py")
