"""Realism heuristics a ledger invariant can't express: timestamps that look computed, not lived.

A script that builds times from a loop index (``time(9, 13 + i)``) gives a pattern a
reviewer can spot. ``mechanical_times`` looks for those patterns per transaction code,
once there are at least ``MIN_POSTINGS`` postings. Times drawn at random trip it about
once in 10,000 at four postings, and far less often with more.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from itertools import pairwise

MIN_POSTINGS = 4


def _clock(ts: datetime) -> str:
    return ts.strftime("%H:%M")


def _pattern(times: list[datetime]) -> str | None:
    """The first mechanical pattern in ``times`` (in time order), or None."""
    of_day = [t.hour * 60 + t.minute for t in times]
    minutes = [t.minute for t in times]
    steps = {b - a for a, b in pairwise(of_day)}
    if len(set(of_day)) == 1:
        return f"all at the same time of day ({_clock(times[0])})"
    if len(set(minutes)) == 1:
        return f"all at the same minute past the hour (:{minutes[0]:02d})"
    distinct = sorted(set(minutes))
    if len(distinct) == len(minutes) and distinct[-1] - distinct[0] == len(minutes) - 1:
        return f"at consecutive minutes past the hour (:{distinct[0]:02d} to :{distinct[-1]:02d})"
    if len(steps) == 1:
        step = steps.pop()
        return f"each the same step ({abs(step)} minutes {'later' if step > 0 else 'earlier'}) from the last"
    return None


def mechanical_times(postings: Iterable[tuple[str, datetime]]) -> list[str]:
    """One problem per transaction code whose times of day follow a mechanical pattern."""
    by_code: dict[str, list[datetime]] = defaultdict(list)
    for code, ts in postings:
        by_code[code].append(ts)
    problems = []
    for code in sorted(by_code):
        times = sorted(by_code[code])
        if len(times) < MIN_POSTINGS:
            continue
        pattern = _pattern(times)
        if pattern:
            clocks = ", ".join(_clock(t) for t in times[:6]) + (", ..." if len(times) > 6 else "")
            problems.append(
                f"{code} times look computed, not drawn: the {len(times)} postings are {pattern} ({clocks}). "
                "Draw each time of day with ctx.time_on or a named draw, not from a loop index or a fixed clock."
            )
    return problems
