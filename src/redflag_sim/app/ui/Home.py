"""Streamlit entrypoint: the launch-token gate, then the pages in workflow order."""

import streamlit as st

from redflag_sim.app.ui.common import require_session

st.set_page_config(page_title="Red flag workbench", page_icon="🚩", layout="wide")
require_session()

pages = st.navigation([
    st.Page("pages/home.py", title="Home", icon="🏠", default=True),
    st.Page("pages/add.py", title="Add red flags", icon="➕"),
    st.Page("pages/triage.py", title="Triage", icon="🗂️"),
    st.Page("pages/meaning.py", title="Meaning", icon="📝"),
    st.Page("pages/check.py", title="Run the check", icon="⚙️"),
    st.Page("pages/behavior.py", title="Review examples", icon="🔎"),
    st.Page("pages/edge.py", title="Edge questions", icon="❓"),
    st.Page("pages/approve.py", title="Approve", icon="✅"),
    st.Page("pages/technical.py", title="Technical details", icon="🛠️"),
    st.Page("pages/settings.py", title="Settings", icon="🔑"),
])
pages.run()
