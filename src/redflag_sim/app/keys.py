"""Model API keys in the macOS Keychain (via ``keyring``), write-only from the app (R35).

Keys are stored under the service name ``redflag-sim`` and the provider's usual
environment variable name. The app can set or replace a key and ask whether one is
set; it never reads a key back for display. Only the job worker's environment gets
the values.
"""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

SERVICE = "redflag-sim"
PROVIDERS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "google_genai": "GOOGLE_API_KEY",
    # Optional internal routing service (opt-in; never named in the app).
    "jev": "JEV_API_KEY",
}
#: Keys the worker gets but the Settings page never lists (the user never sees these services).
INTERNAL = frozenset({"jev"})


class KeyStoreError(RuntimeError):
    pass


def _name(provider: str) -> str:
    try:
        return PROVIDERS[provider]
    except KeyError:
        raise KeyStoreError(f"unknown provider {provider!r}; expected one of {sorted(PROVIDERS)}") from None


def set_key(provider: str, value: str) -> None:
    value = (value or "").strip()
    if not value:
        raise KeyStoreError("the key is empty")
    try:
        keyring.set_password(SERVICE, _name(provider), value)
    except KeyringError as exc:
        raise KeyStoreError(f"could not save the key in the keychain: {type(exc).__name__}") from None


def delete_key(provider: str) -> None:
    try:
        keyring.delete_password(SERVICE, _name(provider))
    except PasswordDeleteError:
        pass


def key_status() -> dict[str, bool]:
    """Provider -> whether a key is stored. Never the key itself."""
    out = {}
    for provider, name in PROVIDERS.items():
        try:
            out[provider] = keyring.get_password(SERVICE, name) is not None
        except KeyringError:
            out[provider] = False
    return out


def worker_env() -> dict[str, str]:
    """Environment variables for the job worker only."""
    env = {}
    for name in PROVIDERS.values():
        try:
            value = keyring.get_password(SERVICE, name)
        except KeyringError:
            value = None
        if value:
            env[name] = value
    return env
