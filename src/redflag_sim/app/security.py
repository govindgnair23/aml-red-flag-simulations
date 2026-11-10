"""Launch token and request checks for the local app (R34).

The launcher generates a random token, passes it to the Streamlit server through the
environment and opens the browser at ``http://127.0.0.1:<port>/?token=<token>``. A
browser session is trusted only after its token matches (constant-time) and its
``Host`` / ``Origin`` headers name this machine and port. Streamlit's own XSRF and CORS
protection stay on as well.
"""

from __future__ import annotations

import hmac
import os
import secrets
from collections.abc import Mapping
from urllib.parse import urlsplit

TOKEN_ENV = "REDFLAG_SIM_LAUNCH_TOKEN"
PORT_ENV = "REDFLAG_SIM_PORT"
LOCAL_HOSTS = ("127.0.0.1", "localhost")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def tokens_match(expected: str | None, given: str | None) -> bool:
    if not expected or not given:
        return False
    return hmac.compare_digest(expected.encode(), given.encode())


def _host_ok(netloc: str, port: int | None) -> bool:
    try:
        parts = urlsplit(f"//{netloc}")
        actual = parts.port
    except ValueError:  # e.g. a port like "8501.evil.example"
        return False
    if parts.hostname not in LOCAL_HOSTS:
        return False
    return port is None or actual == port


def headers_ok(headers: Mapping[str, str], port: int | None) -> tuple[bool, str]:
    """Whether Host and (if sent) Origin name this machine and port."""
    lower = {k.lower(): v for k, v in headers.items()}
    host = lower.get("host", "")
    if not host or not _host_ok(host, port):
        return False, f"unexpected Host header {host!r}"
    origin = lower.get("origin")
    if origin is not None:
        parts = urlsplit(origin)
        if parts.scheme != "http" or not _host_ok(parts.netloc, port):
            return False, f"unexpected Origin header {origin!r}"
    return True, ""


def expected_token() -> str | None:
    return os.environ.get(TOKEN_ENV) or None


def expected_port() -> int | None:
    raw = os.environ.get(PORT_ENV)
    return int(raw) if raw and raw.isdigit() else None
