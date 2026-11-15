"""Shared Streamlit helpers: the service, the launch-token gate, card selection, plain wording."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import streamlit as st

from redflag_sim.app.service import AppError, NotAllowed, Service, Session

#: In-process test seams (``AppTest`` cannot set request headers). Only Python code in the
#: same process can set these; nothing a browser sends can.
SERVICE_OVERRIDE: Service | None = None
HEADERS_OVERRIDE: Mapping[str, str] | None = None

STATE_WORDS = {
    "draft": "Draft: check what it means",
    "meaning_approved": "Meaning confirmed: run the check",
    "needs_attention": "The check did not pass: needs attention",
    "behavior_review": "Ready for your review",
    "approved": "Approved",
    "excluded": "Left out",
}
#: The page where each state's next step happens.
NEXT_PAGE = {
    "draft": ("pages/meaning.py", "Meaning"),
    "meaning_approved": ("pages/check.py", "Run the check"),
    "needs_attention": ("pages/check.py", "Run the check"),
    "behavior_review": ("pages/behavior.py", "Review examples"),
    "approved": ("pages/approve.py", "Approve"),
}


def next_page(card_id: str, state: str) -> tuple[str, str] | None:
    """The page of a card's next step. In review, edge questions come first (they can change the card, R65)."""
    if state == "behavior_review" and service().unresolved_questions(card_id):
        return ("pages/edge.py", "Edge questions")
    return NEXT_PAGE.get(state)


@st.cache_resource
def _default_service() -> Service:
    # Crash recovery runs once in the launcher, before the worker starts (not here, where it
    # could fail a job the worker has just claimed).
    return Service()


def service() -> Service:
    return SERVICE_OVERRIDE if SERVICE_OVERRIDE is not None else _default_service()


def _headers() -> Mapping[str, str]:
    if HEADERS_OVERRIDE is not None:
        return HEADERS_OVERRIDE
    try:
        return dict(st.context.headers)
    except Exception:  # noqa: BLE001 -- no request context: treat as untrusted
        return {}


def require_session() -> Session:
    """Trust this browser session once, from the launcher's token; otherwise stop the page."""
    session = st.session_state.get("session")
    if isinstance(session, Session):
        # Keep the token in the address bar on every page, so a browser reload stays signed in.
        if st.query_params.get("token") != st.session_state.get("_token"):
            st.query_params["token"] = st.session_state["_token"]
        return session
    token = st.query_params.get("token")
    try:
        session = service().open_session(token, _headers())
    except NotAllowed:
        st.title("Red flag workbench")
        st.warning("Please open the app from the launcher: run `uv run redflag-sim app` in Terminal.")
        st.stop()
    st.session_state["session"] = session
    st.session_state["_token"] = token
    return session


def card_picker(states: tuple[str, ...] | None = None) -> str | None:
    """Pick the red flag to work on (remembered across pages)."""
    cards = service().cards()
    if not cards:
        st.info("There are no red flags yet. Start on **Add red flags**.")
        st.page_link("pages/add.py", label="Add red flags", icon="➕")
        return None
    ids = [c["id"] for c in cards]
    current = st.session_state.get("card_id")
    index = ids.index(current) if current in ids else 0
    labels = {c["id"]: f"{c['id']} ({STATE_WORDS.get(c['state'], c['state'])})" for c in cards}
    card_id = st.selectbox("Red flag", ids, index=index, format_func=labels.get, key="card_select")
    st.session_state["card_id"] = card_id
    return card_id


def wrong_step(card_id: str, allowed: tuple[str, ...]) -> bool:
    """When this page is not the card's current step, point to the right one and return True."""
    state = service().card_state(card_id)
    if state in allowed:
        return False
    st.info(f"This red flag is at the step: **{STATE_WORDS.get(state, state)}**.")
    target = next_page(card_id, state)
    if target:
        st.page_link(target[0], label=f"Go to {target[1]}", icon="➡️")
    return True


def institution_problem() -> bool:
    """When the saved institution settings can't be read, say so, link to them and return True."""
    from redflag_sim.world.institution import ProfileError

    try:
        service().institution()
    except ProfileError as exc:
        st.error(f"Your institution settings can't be read ({exc}). Fix them on the Institution page.")
        st.page_link("pages/institution.py", label="Open your institution settings", icon="🏦")
        return True
    return False


def act(fn, *args: Any, success: str | None = None, **kwargs: Any) -> Any:
    """Run a service call, turning its plain-language refusals into a message."""
    try:
        result = fn(*args, **kwargs)
    except AppError as exc:
        st.error(str(exc))
        return None
    if success:
        st.success(success)
    return result


def job_status(job_id: int | None) -> None:
    """Show a job's progress; pages wrap this in a fragment that refreshes it."""
    if job_id is None:
        return
    job = service().job(job_id)
    if job is None:
        return
    if job["state"] in ("queued", "running"):
        st.info(f"Working… {job['progress'] or 'waiting for the worker'}")
    elif job["state"] == "failed":
        st.error(f"That did not finish: {job['error']}")
    else:
        st.success("Done.")


def example_cards_dir() -> Path | None:
    """The repository's prototype cards, when running from a checkout."""
    import redflag_sim

    candidate = Path(redflag_sim.__file__).resolve().parents[2] / "cards"
    return candidate if candidate.is_dir() else None
