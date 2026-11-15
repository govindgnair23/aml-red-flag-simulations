"""App test helpers: an in-memory keychain, scripted authors, a service bound to a temp home."""

from __future__ import annotations

import shutil
from pathlib import Path

import keyring
import pytest
import yaml
from keyring.backend import KeyringBackend
from langchain_core.messages import AIMessage
from stage_a.fakes import ScriptedModel, write

from redflag_sim.app import jobs
from redflag_sim.app.service import Service
from redflag_sim.app.store import AppPaths
from redflag_sim.sandbox import seatbelt
from redflag_sim.sandbox.runner import SANDBOX_ENV, UNTRUSTED_ENV
from redflag_sim.stage_a.backends import as_backend
from redflag_sim.stage_a.examples import POSITIVE

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "stage_a" / "fixtures"
CASH = REPO / "cards" / "rf_cash_structuring"
TOKEN = "launch-token-for-tests"
PORT = 8765
HEADERS = {"Host": f"127.0.0.1:{PORT}", "Origin": f"http://127.0.0.1:{PORT}"}


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


#: App jobs always handle user input, so they need the OS sandbox (guard mode is refused).
needs_os_sandbox = pytest.mark.skipif(not seatbelt.available(), reason="app jobs need the macOS sandbox")


@pytest.fixture(autouse=True)
def default_sandbox_mode(monkeypatch):
    """Use the platform default, whatever the developer's shell selects."""
    monkeypatch.delenv(SANDBOX_ENV, raising=False)
    monkeypatch.delenv(UNTRUSTED_ENV, raising=False)


@pytest.fixture(autouse=True)
def memory_keyring():
    """Never touch the real macOS Keychain in tests."""
    previous = keyring.get_keyring()
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)


def make_service(home: Path, model: ScriptedModel | None = None, *, institution_confirmed: bool = True) -> Service:
    """A service on ``home``; the institution step (R81) is marked done unless a test needs it open."""
    factory = (lambda: as_backend(model)) if model is not None else None
    service = Service(AppPaths(home), token=TOKEN, port=PORT, author_factory=factory)
    if institution_confirmed:
        service.store.set_setting("institution_confirmed", True)
    return service


def detector_replies(sql: Path = FIXTURES / "structuring_calendar.sql", n: int = 1) -> list[AIMessage]:
    return [write("/detector.sql", sql.read_text(), f"d{n}"), AIMessage(content="done")]


def example_replies() -> list[AIMessage]:
    files = {"positive": FIXTURES / "structuring_positive.py"}
    files |= {f"near_miss_c{i}": CASH / "examples" / f"near_miss_c{i}.py" for i in range(1, 5)}
    return [write(f"/examples/{name}.py", path.read_text(), f"x{name}") for name, path in files.items()] + [
        AIMessage(content="examples written")
    ]


def routing_reply(primary: str = "1A", p: float = 0.9, secondary: str = '[{"tag": "5A", "p": 0.6}]',
                  reason: str = "Visible in the deposit amounts and timing.") -> AIMessage:
    return AIMessage(content=f'{{"primary": {{"tag": "{primary}", "p": {p}}}, "secondary": {secondary}, '
                             f'"reason": "{reason}"}}')


def intake_replies() -> list[AIMessage]:
    card = yaml.safe_load((CASH / "card.yaml").read_text())
    return [
        AIMessage(content='```json\n{"red_flags": [{"text": "Several cash deposits just under $10,000 '
                          'within a few days.", "citation": "paragraph 1"}]}\n```'),
        routing_reply(),
        write("/triage.json", '{"class": "transactions", "reason": "Visible in cash deposits."}', "t1"),
        write("/card.yaml", yaml.safe_dump(card, sort_keys=False), "c1"),
        AIMessage(content="drafted"),
    ]


@pytest.fixture(scope="session")
def reviewed_home(tmp_path_factory) -> Path:
    """A home with the cash card past Stage A, waiting for behavior answers."""
    if not seatbelt.available():
        pytest.skip("app jobs need the macOS sandbox")
    with pytest.MonkeyPatch.context() as mp:  # session scope: runs before the function-level env pin
        mp.delenv(SANDBOX_ENV, raising=False)
        mp.delenv(UNTRUSTED_ENV, raising=False)
        return _build_reviewed_home(tmp_path_factory)


def _build_reviewed_home(tmp_path_factory) -> Path:
    home = tmp_path_factory.mktemp("reviewed") / "home"
    service = make_service(home, ScriptedModel(replies=detector_replies()))
    session = service.open_session(TOKEN, HEADERS)
    source = tmp_path_factory.mktemp("src") / "rf_cash_structuring"
    shutil.copytree(CASH, source)
    shutil.copyfile(FIXTURES / "structuring_positive.py", source / "examples" / f"{POSITIVE}.py")
    service.import_card(session, source)
    service.confirm_meaning(session, "rf_cash_structuring")
    service.start_stage_a(session, "rf_cash_structuring")
    jobs.run_pending(service)
    assert service.card_state("rf_cash_structuring") == "behavior_review"
    return home
