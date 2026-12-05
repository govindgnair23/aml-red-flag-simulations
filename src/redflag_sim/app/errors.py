"""The app's plain-language refusals and its trusted session (shared by the service modules)."""

from __future__ import annotations

from dataclasses import dataclass


class AppError(RuntimeError):
    """A plain-language reason an action cannot be done."""


class NotAllowed(AppError):
    """The session or the card's state does not allow this action."""


@dataclass(frozen=True)
class Session:
    """A browser session that passed the launch-token and Host/Origin checks."""

    id: str
