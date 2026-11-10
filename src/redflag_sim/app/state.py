"""The card approval state machine (R34). The only writer of a card's state.

```
draft ──confirm_meaning──► meaning_approved ──stage_a_passed──► behavior_review ──approve──► approved
                              ▲   │ stage_a_failed                    │
                              │   ▼                                   │
                              ├─ needs_attention                      │
                              └──────── edit (version + 1) ◄──────────┴── (also from approved)
```

``edit`` (a parameter change, a clarification, an edge answer, a user example) returns any
card past ``draft`` to ``meaning_approved``; in ``draft`` it stays ``draft``.
"""

from __future__ import annotations

STATES = ("draft", "meaning_approved", "behavior_review", "needs_attention", "approved", "excluded")

_TRANSITIONS: dict[str, dict[str, str]] = {
    "confirm_meaning": {"draft": "meaning_approved"},
    "stage_a_passed": {"meaning_approved": "behavior_review", "needs_attention": "behavior_review"},
    "stage_a_failed": {"meaning_approved": "needs_attention", "needs_attention": "needs_attention"},
    "approve": {"behavior_review": "approved"},
    "edit": {
        "draft": "draft",
        "meaning_approved": "meaning_approved",
        "behavior_review": "meaning_approved",
        "needs_attention": "meaning_approved",
        "approved": "meaning_approved",
    },
    "exclude": {s: "excluded" for s in ("draft", "meaning_approved", "behavior_review", "needs_attention")},
}
EVENTS = tuple(_TRANSITIONS)
#: States in which Stage A may be started.
RUNNABLE = ("meaning_approved", "needs_attention")


class InvalidTransition(RuntimeError):
    """The requested step is not allowed from the card's current state."""


def transition(state: str, event: str) -> str:
    if event not in _TRANSITIONS:
        raise InvalidTransition(f"unknown event {event!r}")
    try:
        return _TRANSITIONS[event][state]
    except KeyError:
        allowed = ", ".join(sorted(_TRANSITIONS[event])) or "none"
        raise InvalidTransition(f"cannot {event.replace('_', ' ')} a card that is {state} (allowed from: {allowed})") from None


def allowed(state: str, event: str) -> bool:
    return state in _TRANSITIONS.get(event, {})
