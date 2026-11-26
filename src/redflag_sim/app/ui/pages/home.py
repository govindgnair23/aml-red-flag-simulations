import streamlit as st

from redflag_sim.app.ui.common import (
    STATE_WORDS,
    act,
    example_cards_dir,
    institution_problem,
    next_page,
    require_session,
    service,
)

session = require_session()
st.title("Red flag workbench")
st.write(
    "Turn a red flag from an advisory into a tested, approved **red flag card**. You decide two things: "
    "what the red flag **means** (a plain sentence with numbers you can change), and whether the system "
    "**behaves** the way you expect on a few example cases. You never need to read code."
)
st.markdown(
    "1. **Add red flags**: paste text or upload an advisory.\n"
    "2. **Triage**: see which red flags can be tested with transaction data.\n"
    "3. **Meaning**: check the sentence and its numbers.\n"
    "4. **Run the check**: the system writes and tests a detector automatically.\n"
    "5. **Edge questions**, then **Review examples**: settle the cases the wording leaves open, then say "
    "whether each example should be flagged.\n"
    "6. **Approve**.\n"
    "7. **Create test data** from the approved red flags, then download it on **Results**."
)

if institution_problem():
    st.stop()
if not service().institution_confirmed():
    st.warning(
        "**Step 1: set up your institution.** Say which transaction types you offer, your limits and teller "
        "hours, so the test data stays believable for you. Checks start once you have done this."
    )
    st.page_link("pages/institution.py", label="Set up your institution", icon="🏦")

cards = service().cards()
unrunnable = service().unrunnable_cards()
st.subheader("Your red flags")
if not cards:
    st.info("No red flags yet. Start with **Add red flags**.")
for c in cards:
    cols = st.columns([3, 3, 2])
    cols[0].markdown(f"**{c['id']}** (version {c['version']})")
    cols[1].write(STATE_WORDS.get(c["state"], c["state"]) + (" (a check is running)" if c["job"] else ""))
    if c["id"] in unrunnable:
        cols[1].caption("Can't run at this institution: " + " ".join(unrunnable[c["id"]]))
    advice = service().recheck_advised(c["id"]) if c["state"] == "approved" else None
    if advice:
        cols[1].caption(advice)
    target = next_page(c["id"], c["state"])
    if target and cols[2].button(f"Next: {target[1]}", key=f"next_{c['id']}"):
        st.session_state["card_id"] = c["id"]
        st.switch_page(target[0])
    if not c["job"]:
        with st.expander(f"Delete {c['id']} / start over"):
            st.write(
                "Deletes this red flag and everything recorded for it: its card, examples, detector, check "
                "results and your answers. To start over, add the red flag again on **Add red flags**."
            )
            if c["state"] == "approved":
                st.warning("This red flag is approved; after deleting it, it can no longer be used for test data.")
            sure = st.checkbox("Yes, delete it", key=f"sure_{c['id']}")
            if st.button("Delete", key=f"delete_{c['id']}", disabled=not sure):
                act(service().delete_card, session, c["id"])
                st.session_state.pop("card_id", None)
                st.rerun()

examples = example_cards_dir()
if examples is not None:
    with st.expander("Try it with the two example red flags"):
        st.write("Loads the cash structuring and funnel account cards as drafts, so you can walk through every step.")
        if st.button("Load the example red flags"):
            known = {c["id"] for c in cards}
            for card_dir in sorted(p for p in examples.iterdir() if (p / "card.yaml").is_file()):
                if card_dir.name not in known:
                    act(service().import_card, session, card_dir)
            st.rerun()
