"""Launch token and Host/Origin checks."""

from __future__ import annotations

import pytest

from redflag_sim.app.security import headers_ok, new_token, tokens_match


def test_tokens() -> None:
    a, b = new_token(), new_token()

    assert a != b and len(a) >= 40
    assert tokens_match(a, a)
    assert not tokens_match(a, b)
    assert not tokens_match(a, None) and not tokens_match(None, None) and not tokens_match("", "")


@pytest.mark.parametrize(
    ("headers", "ok"),
    [
        ({"Host": "127.0.0.1:8501"}, True),
        ({"Host": "localhost:8501", "Origin": "http://localhost:8501"}, True),
        ({"host": "127.0.0.1:8501", "origin": "http://127.0.0.1:8501"}, True),
        ({"Host": "127.0.0.1:9999"}, False),
        ({"Host": "evil.example:8501"}, False),
        ({"Host": "127.0.0.1:8501", "Origin": "http://evil.example"}, False),
        ({"Host": "127.0.0.1:8501", "Origin": "https://127.0.0.1:8501"}, False),
        ({"Host": "127.0.0.1:8501", "Origin": "http://127.0.0.1:8501.evil.example"}, False),
        ({}, False),
    ],
)
def test_headers(headers: dict, ok: bool) -> None:
    assert headers_ok(headers, 8501)[0] is ok
