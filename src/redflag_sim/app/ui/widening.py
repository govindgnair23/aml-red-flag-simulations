"""Widening offers on the run form (R92a): Yes drafts a new segment version, No leaves the red flag out.

The open offers and the "No" answers live in the browser session; the next ``start_run`` passes the
answers as ``left_out``.
"""

from __future__ import annotations

from collections.abc import Sequence

import streamlit as st

from redflag_sim.app import jobs
from redflag_sim.app.service import AppError, Session
from redflag_sim.app.ui.common import service
from redflag_sim.stage_b.ground_truth import plain_name

_OFFERS = "widening_offers"
_LEFT_OUT = "widening_left_out"
_DRAFTING = "widening_drafting"


def remember(offers: Sequence) -> None:
    """Keep the offers a refused start returned, to show until each is answered."""
    st.session_state[_OFFERS] = [{"segment_id": o.segment_id, "flag_id": o.flag_id, "message": o.message}
                                 for o in offers]


def forget() -> None:
    """The run started: drop the offers and answers."""
    for key in (_OFFERS, _LEFT_OUT, _DRAFTING):
        st.session_state.pop(key, None)


def left_out(flag_ids: Sequence[str], segment_ids: Sequence[str]) -> dict[str, list[str]]:
    """The "No" answers that still apply to this choice of red flags and segments."""
    answers: dict[str, list[str]] = st.session_state.get(_LEFT_OUT, {})
    out = {flag: [s for s in segments if s in segment_ids] for flag, segments in answers.items()
           if flag in flag_ids}
    return {flag: segments for flag, segments in out.items() if segments}


def _name(segment_id: str) -> str:
    return next((s["name"] for s in service().segments() if s["segment_id"] == segment_id), segment_id)


def _drop(offer: dict) -> None:
    st.session_state[_OFFERS] = [o for o in st.session_state.get(_OFFERS, []) if o != offer]


def _show_drafting() -> None:
    """Each widening draft this session asked for: being drafted (or drafted), with a link to review it.
    A draft job that failed is shown once with its plain error and then forgotten."""
    drafting: dict[str, int] = st.session_state.get(_DRAFTING, {})
    for segment_id, job_id in list(drafting.items()):
        name = _name(segment_id)
        job = jobs.get(service().store, job_id)
        if job is None or job["state"] == "failed":
            drafting.pop(segment_id)
            error = (job or {}).get("error") or "the job is gone."
            for prefix in ("AppError: ", "NotAllowed: "):  # the app's own errors are already plain words
                error = error.removeprefix(prefix)
            st.error(f"The new version of {name} couldn't be drafted: {error} Answer the question again to "
                     "try once more, or leave the red flag out of this segment.")
            continue
        if job["state"] in jobs.ACTIVE:
            st.info(f"A new version of {name} is being drafted with the activity added. Review and approve it, "
                    "then start the run again.")
        else:
            st.info(f"A new version of {name} was drafted with the activity added. Review and approve it, then "
                    "start the run again.")
        st.page_link("pages/segments.py", label=f"Review and approve the new version of {name}", icon="👥")


def show(session: Session, flag_ids: Sequence[str], segment_ids: Sequence[str]) -> None:
    """Each open offer for the red flags and segments chosen now, with Yes and No; then the answers so far."""
    offers = [o for o in st.session_state.get(_OFFERS, [])
              if o["flag_id"] in flag_ids and o["segment_id"] in segment_ids]
    if offers:
        st.warning("Before this run can start, answer each question below.")
    for i, offer in enumerate(list(offers)):
        with st.container(border=True):
            st.markdown(offer["message"])
            st.caption("Yes drafts a new version of the segment for you to review and approve; the run then uses "
                       "it. No keeps the segment as it is and places this red flag only in the other segments.")
            cols = st.columns(2)
            if cols[0].button("Yes, add it", key=f"widen_yes_{i}"):
                try:
                    job_id = service().widen_segment(session, offer["segment_id"], offer["flag_id"])
                except AppError as exc:
                    st.error(str(exc))
                else:
                    drafting = st.session_state.setdefault(_DRAFTING, {})
                    drafting[offer["segment_id"]] = job_id
                    st.session_state["segment_id"] = offer["segment_id"]
                    _drop(offer)
                    st.rerun()
            if cols[1].button("No, leave it out of this segment", key=f"widen_no_{i}"):
                answers = st.session_state.setdefault(_LEFT_OUT, {})
                kept = answers.setdefault(offer["flag_id"], [])
                if offer["segment_id"] not in kept:
                    kept.append(offer["segment_id"])
                _drop(offer)
                st.rerun()
    _show_drafting()
    answers = st.session_state.get(_LEFT_OUT, {})
    for flag_id, left in left_out(flag_ids, segment_ids).items():
        for segment_id in left:
            st.caption(f"{plain_name(flag_id)} is left out of {_name(segment_id)} in this run.")
    if answers and st.button("Ask me again about the red flags I left out"):
        st.session_state.pop(_LEFT_OUT, None)
        st.rerun()
