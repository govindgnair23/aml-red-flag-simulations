"""Pieces of the "Customer segments" page: the preview, one control per setting, and clash results.

Everything shown uses setting labels and plain names; setting keys, ids and kind codes never reach
the page.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pandas as pd
import streamlit as st

from redflag_sim.app.service import AppError, Session
from redflag_sim.app.ui.common import act, service
from redflag_sim.segments.template import Range, SegmentTemplate, TemplateError
from redflag_sim.segments.vocabulary import COUNTRIES, SETTINGS, SHARE_KEYS, Setting
from redflag_sim.stage_b.ground_truth import plain_name


def choice_words(value: str) -> str:
    words = value.replace("_", " ")
    return words[:1].upper() + words[1:]


def show_preview(segment_id: str) -> None:
    """The plain summary, one sample month and the year of a customer drawn from the latest version."""
    try:
        preview = service().segment_preview(segment_id)
    except AppError as exc:
        st.warning(str(exc))
        return
    st.markdown("\n".join(f"- {line}" for line in preview.summary))
    if preview.month:
        st.markdown(f"**A sample month: {preview.month[0]['date'][:7]}**")
        st.dataframe(pd.DataFrame([{"Date": r["date"], "Activity": r["activity"], "In or out": r["direction"],
                                    "Amount ($)": r["amount"]} for r in preview.month]),
                     hide_index=True, width="stretch")
    else:
        st.caption("This sample customer had no transactions in the last month.")
    st.markdown("**The whole year: total value of transactions each month** (shows seasonality)")
    st.bar_chart(pd.DataFrame({"Month": [m for m, _ in preview.year],
                               "Total value ($)": [v for _, v in preview.year]}), x="Month", y="Total value ($)")


def _unit_words(setting: Setting) -> str:
    if setting.key in SHARE_KEYS:
        return f"Percent: {setting.unit.removeprefix('% ')}"
    if setting.unit == "$":
        return "Dollars a month"
    return setting.unit.capitalize()


def _range_control(t: SegmentTemplate, setting: Setting) -> Range | None:
    current = t.settings.get(setting.key)
    share = setting.key in SHARE_KEYS
    scale = 100.0 if share else 1.0
    low, high = (current.low, current.high) if isinstance(current, Range) else (0.0, 0.0)
    cols = st.columns([3, 2, 2])
    cols[0].markdown(f"**{setting.label}**")
    cols[0].caption(_unit_words(setting))
    step = 1.0 if share or setting.unit in ("per month", "per year", "people", "suppliers") else (
        100.0 if setting.unit == "$" else 0.5)
    key = f"seg_{t.segment_id}_{t.version}_{setting.key}"
    new_low = cols[1].number_input(f"{setting.label}, lowest", min_value=0.0, max_value=100.0 if share else None,
                                   value=round(low * scale, 2), step=step, key=f"{key}_low")
    new_high = cols[2].number_input(f"{setting.label}, highest", min_value=0.0,
                                    max_value=100.0 if share else None, value=round(high * scale, 2), step=step,
                                    key=f"{key}_high")
    new = Range(round(new_low / scale, 4), round(new_high / scale, 4))
    if (round(new.low, 4), round(new.high, 4)) == (round(low, 4), round(high, 4)):
        return None
    return new


def _list_control(t: SegmentTemplate, setting: Setting) -> tuple[str, ...] | None:
    current = tuple(t.settings.get(setting.key) or ())
    options = list(setting.choices) if setting.kind == "choice" else list(COUNTRIES)
    help_text = None if setting.kind == "choice" else "Two-letter country codes, such as MX for Mexico."
    picked = st.multiselect(setting.label, options, default=[v for v in current if v in options],
                            format_func=choice_words if setting.kind == "choice" else str, help=help_text,
                            key=f"seg_{t.segment_id}_{t.version}_{setting.key}")
    return None if tuple(picked) == current else tuple(picked)


def setting_controls(t: SegmentTemplate) -> dict[str, Any]:
    """One control per setting of this customer type; returns the settings the user changed."""
    changes: dict[str, Any] = {}
    for setting in SETTINGS.values():
        if t.customer_type not in setting.customer_types:
            continue
        new = _range_control(t, setting) if setting.kind == "range" else _list_control(t, setting)
        if new is not None:
            changes[setting.key] = new
    return changes


def save_changes(session: Session, t: SegmentTemplate, changes: dict[str, Any]) -> bool:
    """Save the changes as one new draft version. One change goes through ``adjust_segment``; several
    together (shares that must still add up) are saved as one version, checked as a whole."""
    if len(changes) == 1:
        [(key, value)] = changes.items()
        written = (value.low, value.high) if isinstance(value, Range) else list(value)
        return act(service().adjust_segment, session, t.segment_id, key, written) is not None
    try:
        changed = dataclasses.replace(t, settings={**t.settings, **changes})
    except TemplateError as exc:
        st.error(str(exc))
        return False
    return act(service().save_draft, session, changed) is not None


def show_clashes(segment_id: str) -> None:
    """Each approved red flag that clashes with this segment, its example, and a way to its page."""
    found = False
    for card in service().cards():
        if card["state"] != "approved":
            continue
        lines = service().segment_clashes([card["id"]], [segment_id])
        if not lines:
            continue
        found = True
        name = plain_name(card["id"])
        with st.container(border=True):
            st.error(f"**{name}** clashes with this segment's ordinary customers, so runs that combine them "
                     "are refused.")
            st.markdown("\n".join(f"- {line}" for line in lines))
            st.caption("What you can do: adjust a setting above so ordinary customers no longer look like this "
                       "red flag, then approve the new version; or open the red flag and send it back for review.")
            if st.button(f"Open {name}", key=f"clash_{segment_id}_{card['id']}"):
                st.session_state["card_id"] = card["id"]
                st.switch_page("pages/approve.py")
    if not found:
        st.caption("No clash with an approved red flag has been found for this segment. A check that is still "
                   "running shows its result here when it finishes.")
