import streamlit as st

from redflag_sim.app.ui.common import (
    act,
    card_picker,
    require_session,
    service,
    wrong_step,
)
from redflag_sim.cards import rule_warnings
from redflag_sim.cards.render import render_card

session = require_session()
st.title("Meaning")
st.write(
    "**What you are deciding:** whether this sentence says what the red flag means. The numbers are editable; "
    "each has a short reason. **What happens next:** when you confirm, the system writes test cases and a "
    "detector, and checks them automatically."
)
card_id = card_picker()
if card_id is None:
    st.stop()
state = service().card_state(card_id)
if wrong_step(card_id, ("draft", "meaning_approved", "needs_attention", "behavior_review", "approved")):
    st.stop()
card = service().card(card_id)
if state != "draft":
    st.info("The meaning was already confirmed. Changing a number creates a new version that must be checked again.")

st.caption(card.source.document + (f", {card.source.citation}" if card.source.citation else ""))
with st.expander("The source text"):
    st.write(card.source.text)

RULE_WORDS = {">=": "at least", ">": "more than", "<=": "at most", "<": "below", "==": "exactly",
              "!=": "anything but", "multiple_of": "a multiple of"}
warnings = dict(rule_warnings(card))
if warnings:
    st.warning("Some rules look mis-drafted. Check them below before running the check.")

edits: dict[str, object] = {}
semantics: dict[str, str] = {}
comparisons: dict[str, str] = {}
tolerances: dict[str, float] = {}
for i, line in enumerate(render_card(card), start=1):
    st.markdown(f"**{i}.** {line.text}")
    for field in line.fields:
        p = field.param
        cols = st.columns([2, 5])
        if p.unit in ("code", "state"):
            value = cols[0].text_input(field.ref, value=str(p.value), key=f"v_{field.ref}", label_visibility="collapsed")
        else:
            step = 0.01 if p.unit in ("usd", "ratio") else 1.0
            value = cols[0].number_input(field.display, value=float(p.value), step=step, key=f"v_{field.ref}")
            value = int(value) if p.unit in ("count", "days") else round(value, 2)
        cols[1].caption(f"{field.display}: {p.why or ''}")
        if value != p.value:
            edits[field.ref] = value
        rule = p.comparison
        if p.unit in ("usd", "count", "ratio"):
            options = [c for c in RULE_WORDS if c != "multiple_of" or p.unit in ("usd", "count")]
            rule = cols[0].selectbox("Rule", options, index=options.index(p.comparison), format_func=RULE_WORDS.get,
                                     key=f"c_{field.ref}")
            if rule != p.comparison:
                comparisons[field.ref] = rule
        if rule == "multiple_of" and p.unit == "usd":  # shown as soon as "a multiple of" is chosen
            percent = cols[0].number_input(
                "Near-round tolerance (% of the step)", min_value=0.0, max_value=49.0, step=1.0,
                value=float(round((p.tolerance or 0) * 100, 2)), key=f"t_{field.ref}",
                help="0 = exactly round. 5 with a $100 step = within $5 of a multiple of $100.",
            )
            if round(percent / 100, 4) != round(p.tolerance or 0, 4):
                tolerances[field.ref] = round(percent / 100, 4)
        if field.ref in warnings:
            cols[1].warning(warnings[field.ref])
        if p.unit == "days":
            options = ["calendar_days", "rolling_hours"]
            words = {"calendar_days": "whole calendar days", "rolling_hours": "a rolling window of hours"}
            chosen = cols[1].radio("Count the days as", options, index=options.index(p.semantics or "calendar_days"),
                                   format_func=words.get, horizontal=True, key=f"s_{field.ref}")
            if chosen != p.semantics:
                semantics[field.ref] = chosen

if edits or semantics or comparisons or tolerances:
    if st.button("Save changes"):
        for ref in sorted(set(edits) | set(semantics) | set(comparisons) | set(tolerances)):
            act(service().edit_param, session, card_id, ref, edits.get(ref), semantics=semantics.get(ref),
                comparison=comparisons.get(ref), tolerance=tolerances.get(ref))
        st.rerun()
elif state == "draft" and st.button("This is what the red flag means: confirm", type="primary"):
    act(service().confirm_meaning, session, card_id)
    st.rerun()
if state in ("meaning_approved", "needs_attention") and not (edits or semantics or comparisons or tolerances):
    st.page_link("pages/check.py", label="Next: run the check", icon="➡️")
if card.notes:
    st.caption(f"Left out of this card: {card.notes}")
