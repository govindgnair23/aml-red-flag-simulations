"""Suite-wide isolation for the institution profile."""

from __future__ import annotations

import pytest

from redflag_sim.app.store import HOME_ENV
from redflag_sim.institution_runtime import INSTITUTION_ENV
from redflag_sim.world.core import use_institution


@pytest.fixture(autouse=True)
def _default_institution(tmp_path_factory, monkeypatch):
    """Every test starts on the default profile: no env path, no saved app profile, no override.

    A developer's shell (``REDFLAG_SIM_INSTITUTION``) or a saved profile in the real app home
    must never leak into a test, and one test's ``use_institution`` must not leak into the next.
    Tests that need an app home set ``REDFLAG_SIM_APP_HOME`` themselves, which wins.
    """
    monkeypatch.delenv(INSTITUTION_ENV, raising=False)
    monkeypatch.setenv(HOME_ENV, str(tmp_path_factory.mktemp("app-home")))
    use_institution(None)
    yield
    use_institution(None)
