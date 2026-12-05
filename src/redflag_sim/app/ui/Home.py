"""Streamlit entrypoint: the launch-token gate, then the pages in workflow order."""

import streamlit as st

from redflag_sim.app.stamp import code_changed

st.set_page_config(page_title="Red flag workbench", page_icon="🚩", layout="wide")
if code_changed():  # this file is re-read on every run; the modules below may be older
    st.title("Red flag workbench")
    st.warning(
        "The app was updated while it was running. Restart it to use the new version: press **Ctrl+C** in "
        "Terminal, then run `uv run redflag-sim app` again. Your work is saved."
    )
    st.stop()

from redflag_sim.app.ui.common import (
    require_session,
)

require_session()

pages = st.navigation([
    st.Page("pages/institution.py", title="Your institution", icon="🏦"),
    st.Page("pages/segments.py", title="Customer segments", icon="👥"),
    st.Page("pages/home.py", title="Home", icon="🏠", default=True),
    st.Page("pages/add.py", title="Add red flags", icon="➕"),
    st.Page("pages/triage.py", title="Triage", icon="🗂️"),
    st.Page("pages/meaning.py", title="Meaning", icon="📝"),
    st.Page("pages/check.py", title="Run the check", icon="⚙️"),
    st.Page("pages/edge.py", title="Edge questions", icon="❓"),
    st.Page("pages/behavior.py", title="Review examples", icon="🔎"),
    st.Page("pages/approve.py", title="Approve", icon="✅"),
    st.Page("pages/runs.py", title="Create test data", icon="🧪"),
    st.Page("pages/results.py", title="Results", icon="📦"),
    st.Page("pages/technical.py", title="Technical details", icon="🛠️"),
    st.Page("pages/settings.py", title="Settings", icon="🔑"),
])
pages.run()
