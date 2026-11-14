import streamlit as st

from redflag_sim.app.ui.common import (
    act,
    card_picker,
    require_session,
    service,
    wrong_step,
)
from redflag_sim.cards.render import render_text

session = require_session()
st.title("Approve")
st.write(
    "**What you are deciding:** that this red flag card means what it says and behaves as you expect. "
    "**What happens next:** the card and its detector are frozen (this version and the detector's fingerprint "
    "are recorded with your name and the time) and can be used to generate test data."
)
card_id = card_picker()
if card_id is None or wrong_step(card_id, ("behavior_review", "approved")):
    st.stop()
card = service().card(card_id)
state = service().card_state(card_id)
st.markdown(f"**{card_id}**, version {card.version}")
st.text(render_text(card))
summary = service().stage_a_summary(card_id) or {}
if summary.get("sweep"):
    s = summary["sweep"]
    st.caption(f"Automatic check: {s.get('pass', 0)} of {s.get('variants', 0)} variations behaved as the card says; "
               "the detector stayed silent on ordinary bank activity."
               + (f" {s['within_margin']} fell inside a \"roughly\" number's margin, where either result is right."
                  if s.get("within_margin") else ""))

if state == "approved":
    st.success("Approved.")
    for entry in service().audit(card_id):
        if entry["event"] == "approved":
            r = entry["record"]
            st.caption(f"Approved by {r['approved_by']} at {r['approved_at']}; version {r['card_version']}; "
                       f"detector fingerprint {r['detector_sha256'][:16]}…")
else:
    blockers = service().approval_blockers(card_id)
    if blockers:
        st.warning("Not ready yet:")
        for b in blockers:
            st.write(f"- {b}")
        st.write("Answer what is listed above, then come back here to approve.")
        if any(b.startswith(("Example not answered", "You were not sure", "You disagreed")) for b in blockers):
            st.page_link("pages/behavior.py", label="Go to Review examples to answer each example", icon="➡️")
        if any(b.startswith("Answer on Meaning") for b in blockers):
            st.page_link("pages/meaning.py", label="Go to Meaning to answer the open questions", icon="📝")
        if any(b.startswith("Edge question") for b in blockers):
            st.page_link("pages/edge.py", label="Go to Edge questions", icon="➡️")
        if any("check" in b for b in blockers):
            st.page_link("pages/check.py", label="Go to Run the check", icon="➡️")
    elif st.button("Approve this red flag", type="primary"):
        if act(service().approve, session, card_id, success="Approved."):
            st.rerun()

st.download_button("Download the evidence pack", data=service().evidence_pack(card_id),
                   file_name=f"{card_id}_v{card.version}_evidence.zip", mime="application/zip")
