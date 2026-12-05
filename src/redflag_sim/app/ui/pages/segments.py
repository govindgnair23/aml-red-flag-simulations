import streamlit as st

from redflag_sim.app.ui.common import (
    act,
    institution_problem,
    job_status,
    require_session,
    service,
)
from redflag_sim.app.ui.segment_controls import (
    save_changes,
    setting_controls,
    show_clashes,
    show_preview,
)
from redflag_sim.segments.fit import kind_words
from redflag_sim.segments.template import validate_template
from redflag_sim.stage_b.ground_truth import plain_name

SEGMENT_WORDS = {
    "draft": "Draft: review it, then approve",
    "approved": "Approved: runs can use it",
    "needs_review": "Needs review: the institution's settings changed",
    "retired": "Replaced by a newer version",
}

session = require_session()
st.title("Customer segments")
st.write(
    "**What you are deciding:** which kinds of ordinary customers the test data is made of, and what normal "
    "activity looks like for each (income or revenue, how much arrives in cash, card spending, payments abroad "
    "and so on). Red flags are planted among customers from these segments, so each one sits among its peers. "
    "**What happens next:** once you approve a segment, the app checks it against every approved red flag, and "
    "runs on **Create test data** can draw customers from it."
)
if institution_problem():
    st.stop()


@st.fragment(run_every="3s")
def _progress(state_key: str) -> None:
    """A queued job's progress; when it finishes, show the page again with its result."""
    job_id = st.session_state.get(state_key)
    record = service().job(job_id) if job_id else None
    if record is None:
        return
    if record["state"] in ("queued", "running"):
        job_status(job_id)
    elif st.session_state.get(f"{state_key}_shown") != job_id:
        st.session_state[f"{state_key}_shown"] = job_id
        if record["state"] == "done" and record["kind"] == "segment_draft":
            st.session_state["segment_id"] = record["payload"]["segment_id"]  # open the new draft
        st.rerun()
    else:
        job_status(job_id)


def _pick(name: str, description: str) -> None:
    st.session_state["new_segment_name"] = name
    st.session_state["new_segment_description"] = description


# ------------------------------------------------------------------ suggestions (R84, R85)
st.subheader("Suggested segments")
about = service().institution_about()
if about.get("kind") is None:
    st.info("Say what kind of institution this is on **Your institution**, and the AI suggests segments typical "
            "for you. You can still describe your own below.")
    st.page_link("pages/institution.py", label="Your institution", icon="🏦")
elif st.button("Suggest segments"):
    job = act(service().suggest_segments, session)
    if job:
        st.session_state["suggest_job"] = job
_progress("suggest_job")
suggestions = (service().segment_suggestions() or {}).get("items", [])
for n, item in enumerate(s for s in suggestions if not s.get("coming_later")):
    cols = st.columns([5, 2])
    cols[0].markdown(f"**{item['name']}**: {item['description']}")
    cols[1].button(f"Draft {item['name']}", key=f"pick_{n}", on_click=_pick,
                   args=(item["name"], item["description"]))
later = [s for s in suggestions if s.get("coming_later")]
if later:
    st.markdown("**Coming later** (the settings can't describe these yet, so they are not approximated):")
    st.markdown("\n".join(f"- **{s['name']}**: {s['description']} *Why not yet:* {s['reason']}" for s in later))

# ------------------------------------------------------------------ describe your own (R84, R86, R92)
st.subheader("Describe your own")
st.caption("Or choose **Draft** on a suggestion above. The AI drafts the settings; you review them below.")
name = st.text_input("Name of the segment", key="new_segment_name", placeholder="Small restaurants")
description = st.text_area("Who they are, in a sentence or two", key="new_segment_description",
                           placeholder="Family-run restaurants with a few staff, paid mostly by card and cash")
card_labels: dict[str, str] = {}
for c in service().cards():
    label = plain_name(c["id"])
    card_labels[label if label not in card_labels else f"{label} ({len(card_labels) + 1})"] = c["id"]
planned = st.multiselect(
    "Red flags you plan to test in this segment", list(card_labels),
    help="Any red flag in the app, approved or not. The segment's ordinary customers then have that kind of "
         "activity too (at a realistic level), so the red flag doesn't stand out just by its type.")
st.page_link("pages/add.py", label="Add red flags that aren't in the app yet", icon="➕")
if st.button("Draft this segment", type="primary"):
    job = act(service().draft_segment, session, name, description, [card_labels[p] for p in planned])
    if job:
        st.session_state["draft_job"] = job
for line in service().draft_warnings(st.session_state["draft_job"]) if st.session_state.get("draft_job") else []:
    st.warning(line)
_progress("draft_job")

# ------------------------------------------------------------------ one segment (R86, R88, R96)
st.subheader("Your segments")
segments = {s["segment_id"]: s for s in service().segments()}
if not segments:
    st.info("No segments yet. Draft one above.")
    st.stop()
ids = list(segments)
current = st.session_state.get("segment_id")
segment_id = st.selectbox("Customer segment", ids, index=ids.index(current) if current in ids else 0,
                          format_func=lambda s: f"{segments[s]['name']} ({SEGMENT_WORDS.get(segments[s]['state'])})")
st.session_state["segment_id"] = segment_id
entry = segments[segment_id]
template = service().segment(segment_id)
st.caption(f"Version {template.version}: {SEGMENT_WORDS.get(entry['state'], entry['state'])}."
           + (f" Runs use version {entry['approved_version']} until you approve this one."
              if entry["approved_version"] and entry["approved_version"] != template.version else ""))
if entry["job"]:
    st.session_state[f"redraft_{segment_id}"] = entry["job"]["id"]
    st.info("A new version of this segment is being drafted. It appears here when it is ready.")
_progress(f"redraft_{segment_id}")

notes = service().segment_draft_notes(segment_id)
if notes.get("planned_card_ids"):
    st.markdown("**Red flags planned for this segment:** "
                + ", ".join(plain_name(c) for c in notes["planned_card_ids"]))
if notes.get("dropped_kinds"):
    st.warning("Left out: the planned red flags need " + ", ".join(kind_words(notes["dropped_kinds"]))
               + ", which no setting for these customers can make at this institution.")
if notes.get("changed"):
    st.caption("Settings changed in this version: " + ", ".join(notes["changed"]) + ".")
if notes.get("forced"):
    st.warning("Changed although you didn't ask, because the segment wouldn't be valid otherwise: "
               + ", ".join(notes["forced"]) + ". Check them below.")
for line in service().segment_planned_fit(segment_id):
    st.warning(line)

st.markdown(f"**{template.name}**: {template.description}")
show_preview(segment_id)

st.markdown("**Settings**")
st.caption("Changing a setting saves a new version, which needs your approval before runs use it.")
changes = setting_controls(template)
if changes and st.button("Save changes") and save_changes(session, template, changes):
    st.rerun()

st.markdown("**Ask me more**")
st.caption("The AI asks about what it is unsure of, then drafts a new version from your answers.")
if st.button("Ask me more", disabled=bool(entry["job"])):
    job = act(service().ask_more, session, segment_id)
    if job:
        st.session_state[f"questions_{segment_id}"] = job
_progress(f"questions_{segment_id}")
questions = service().segment_questions(segment_id)
answers = {q["setting"]: st.text_input(q["text"], key=f"answer_{segment_id}_{template.version}_{i}")
           for i, q in enumerate(questions)}
if questions and st.button("Send my answers", disabled=bool(entry["job"])):
    job = act(service().answer_questions, session, segment_id, answers)
    if job:
        st.session_state[f"redraft_{segment_id}"] = job
        st.rerun()

st.markdown("**Approve**")
problems = validate_template(template, service().institution())
if problems:
    st.warning("Not ready to approve:")
    st.markdown("\n".join(f"- {p}" for p in problems))
if entry["state"] == "approved":
    st.success(f"Version {template.version} is approved; runs can use it.")
elif st.button("Approve this segment", type="primary",
               disabled=bool(problems) or entry["state"] not in ("draft", "needs_review")
                         or bool(entry["job"])) and act(
        service().approve_segment, session, segment_id, success="Approved."):
    st.rerun()

if entry["approved_version"]:
    st.markdown("**Checked against the approved red flags**")
    show_clashes(segment_id)
