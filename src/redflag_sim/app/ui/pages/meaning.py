import streamlit as st

from redflag_sim.app.ui.common import (
    act,
    card_picker,
    institution_problem,
    require_session,
    service,
    wrong_step,
)
from redflag_sim.cards import rule_warnings
from redflag_sim.cards.render import SEMANTICS_WORDS, format_value, render_card
from redflag_sim.cards.scope import CODE_WORDS, DIRECTION_WORDS, DIRECTIONS, codes_for

session = require_session()
st.title("Meaning")
st.write(
    "**What you are deciding:** whether this sentence says what the red flag means. The numbers are editable; "
    "each has a short reason. For each condition that counts or adds up transactions, you also say which "
    "transactions count, and for each number whether it is a firm line or only roughly that value. "
    "**What happens next:** when you confirm, the system writes test cases and a detector, and checks them "
    "automatically."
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
PRECISION_WORDS = {"firm": "A firm line", "approximate": "Roughly that value"}
warnings = dict(rule_warnings(card))
if warnings:
    st.warning("Some rules look mis-drafted. Check them below before running the check.")
missing = service().unanswered(card_id)
if missing:
    st.warning("Some questions below are not answered yet. Answer them, then save, before you confirm:")
    for text in missing:
        st.write(f"- {text}")


def _suggested_margin(p) -> float:
    """A starting point for "how close is close enough", in the parameter's own unit (never applied unasked)."""
    if p.margin:
        return float(p.margin)
    return {"ratio": 0.05, "usd": round(abs(p.value) * 0.05, 2), "count": 1.0, "days": 1.0}.get(p.unit, 1.0)


edits: dict[str, object] = {}
semantics: dict[str, str] = {}
comparisons: dict[str, str] = {}
tolerances: dict[str, float] = {}
precisions: dict[str, tuple[str, float | None]] = {}
scopes: dict[str, dict[str, object]] = {}
for i, line in enumerate(render_card(card), start=1):
    st.markdown(f"**{i}.** {line.text}")
    for field in line.fields:
        p = field.param
        cols = st.columns([2, 5])
        if p.unit in ("code", "state"):
            value = cols[0].text_input(f"Value in condition {i}", value=str(p.value), key=f"v_{field.ref}",
                                       label_visibility="collapsed")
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
            words = {s: w[0].upper() + w[1:] for s, w in SEMANTICS_WORDS.items()}
            chosen = cols[1].radio("How the days are counted", options,
                                   index=options.index(p.semantics or "calendar_days"),
                                   format_func=words.get, key=f"s_{field.ref}")
            if chosen != p.semantics:
                semantics[field.ref] = chosen
        if p.numeric and rule != "multiple_of":
            shown = format_value(p)
            precision = cols[1].radio(
                f"Is {shown} a firm line, or roughly {shown}?", list(PRECISION_WORDS), format_func=PRECISION_WORDS.get,
                index=list(PRECISION_WORDS).index(p.precision) if p.precision in PRECISION_WORDS else None,
                horizontal=True, key=f"pr_{field.ref}",
            )
            if p.precision_why:
                cols[1].caption(p.precision_why)
            margin = None
            if precision == "approximate":
                suggested = _suggested_margin(p)
                if p.unit == "ratio":
                    points = cols[1].number_input("How close is close enough? (percentage points, give or take)",
                                                  min_value=0.5, max_value=49.0, step=0.5,
                                                  value=float(round(suggested * 100, 2)), key=f"m_{field.ref}")
                    margin = round(points / 100, 4)
                else:
                    unit = {"usd": "dollars", "count": "", "days": "days"}.get(p.unit, "")
                    margin = cols[1].number_input(
                        f"How close is close enough? (give or take{', in ' + unit if unit else ''})",
                        min_value=0.01 if p.unit == "usd" else 1.0, step=0.01 if p.unit == "usd" else 1.0,
                        value=float(suggested), key=f"m_{field.ref}")
                    margin = round(margin, 2) if p.unit == "usd" else int(margin)
            if precision is not None and (precision != p.precision or (
                    precision == "approximate" and margin != p.margin)):
                precisions[field.ref] = (precision, margin)
    condition = card.conditions[i - 1]
    if condition.aggregate:
        with st.container(border=True):
            scope = condition.scope
            st.markdown(f"**{(scope.question if scope and scope.question else 'Which transactions count here?')}**")
            if scope and scope.why:
                st.caption(scope.why)
            same_options = list(condition.depends_on)
            mode = "choose"
            if same_options:
                labels = {"choose": "Choose the kinds of transactions"} | {
                    dep: f"The same transactions as condition {[c.id for c in card.conditions].index(dep) + 1}"
                    for dep in same_options}
                current = (scope.same_as if scope and scope.same_as else "choose") if scope else None
                mode = st.radio("This condition counts", list(labels), format_func=labels.get,
                                index=list(labels).index(current) if current in labels else None,
                                key=f"ss_{condition.id}")
            if mode == "choose":
                current_codes = set(scope.codes) if scope and scope.same_as is None else set()
                directions = [scope.direction] if scope and scope.direction else list(DIRECTIONS)
                picked: list[str] = []
                for direction in directions:
                    if len(directions) > 1:
                        st.caption(DIRECTION_WORDS[direction].capitalize())
                    for code in codes_for(direction):
                        if st.checkbox(CODE_WORDS[code], value=code in current_codes, key=f"sc_{condition.id}_{code}"):
                            picked.append(code)
                if picked and (scope is None or scope.same_as is not None or set(picked) != current_codes):
                    scopes[condition.id] = {"codes": picked}
            elif mode is not None and (scope is None or scope.same_as != mode):
                scopes[condition.id] = {"same_as": mode}

pending = edits or semantics or comparisons or tolerances or precisions or scopes
if pending:
    if st.button("Save changes"):
        for ref in sorted(set(edits) | set(semantics) | set(comparisons) | set(tolerances) | set(precisions)):
            precision, margin = precisions.get(ref, (None, None))
            act(service().edit_param, session, card_id, ref, edits.get(ref), semantics=semantics.get(ref),
                comparison=comparisons.get(ref), tolerance=tolerances.get(ref), precision=precision, margin=margin)
        for cid, answer in scopes.items():
            act(service().set_scope, session, card_id, cid, **answer)
        st.rerun()
elif state == "draft" and st.button("This is what the red flag means: confirm", type="primary",
                                    disabled=bool(missing)):
    act(service().confirm_meaning, session, card_id)
    st.rerun()
if state in ("meaning_approved", "needs_attention") and not pending and not missing:
    st.page_link("pages/check.py", label="Next: run the check", icon="➡️")
if not institution_problem():
    for warning in service().range_warnings(card_id):
        st.info(f"At your institution: {warning}")
if card.notes:
    st.caption(f"Left out of this card: {card.notes}")
