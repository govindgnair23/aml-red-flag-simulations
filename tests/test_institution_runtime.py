"""The runner supplies the institution profile to sandboxed builds; the parent re-checks the export."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from redflag_sim.institution_runtime import INSTITUTION_ENV, active_profile, recheck
from redflag_sim.stage_a.examples import run_example
from redflag_sim.stage_b.episode import run_build
from redflag_sim.world.institution import (
    INSTITUTION_ERROR_PREFIX,
    Profile,
    ProfileError,
    save_profile,
)

TWO_ATM = '''
from redflag_sim.world import World

EXPECTED = "fire"
BREAKS = None
DESCRIPTION = "two ATM withdrawals on one day"
SEED = 7
BRANCH_SEED = None


def build(settings=None):
    world = World(seed=SEED)
    c = world.add_customer(occupation="nurse", onboarded="2025-01-01")
    a = world.open_account(c, opened="2025-01-02", opening_balance=5000)
    world.post(a, "debit", "ATM_WITHDRAWAL", 600, "2025-01-13T09:00", evidence=True)
    world.post(a, "debit", "ATM_WITHDRAWAL", 600, "2025-01-13T15:00", evidence=True)
    return world
'''

BYPASS = '''
from redflag_sim.world import World
from redflag_sim.world.core import use_institution
from redflag_sim.world.institution import Profile

EXPECTED = "fire"
SEED = 7
BRANCH_SEED = None


def build(settings=None):
    data = Profile.default().to_dict()
    data["limits"] = {}
    use_institution(Profile.from_dict(data))
    world = World(seed=SEED)
    c = world.add_customer(occupation="nurse", onboarded="2025-01-01")
    a = world.open_account(c, opened="2025-01-02", opening_balance=5000)
    world.post(a, "debit", "ATM_WITHDRAWAL", 3000, "2025-01-13T09:00", evidence=True)
    return world
'''


def _permissive_atm() -> Profile:
    data = Profile.default().to_dict()
    data["limits"]["ATM_WITHDRAWAL"] = {"individual": {"daily": 2000}}
    return Profile.from_dict(data)


def _script(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / f"{name}.py"
    path.write_text(text)
    return path


def test_active_profile_reads_the_env_path_and_defaults_without_it(tmp_path, monkeypatch):
    assert active_profile() == Profile.default()
    path = tmp_path / "institution.yaml"
    save_profile(_permissive_atm(), path)
    monkeypatch.setenv(INSTITUTION_ENV, str(path))
    assert active_profile() == _permissive_atm()
    path.write_text("offered: [NOT_A_CODE]\n")
    with pytest.raises(ProfileError):
        active_profile()
    monkeypatch.setenv(INSTITUTION_ENV, str(tmp_path / "missing.yaml"))
    with pytest.raises(ProfileError, match="missing"):
        active_profile()  # fails closed rather than falling back to the defaults


def test_active_profile_falls_back_to_the_app_home(tmp_path, monkeypatch):
    from redflag_sim.app.store import HOME_ENV, AppPaths

    monkeypatch.setenv(HOME_ENV, str(tmp_path))
    save_profile(_permissive_atm(), AppPaths.default().institution)
    assert active_profile() == _permissive_atm()


@pytest.mark.parametrize("runner", ["example", "episode"])
def test_script_world_obeys_the_supplied_profile(tmp_path, runner):
    script = _script(tmp_path, "two_atm", TWO_ATM)
    run = run_example if runner == "example" else run_build
    failed = run(script, tmp_path / "default", institution=Profile.default())
    assert not failed.ok
    assert INSTITUTION_ERROR_PREFIX in failed.error
    built = run(script, tmp_path / "permissive", institution=_permissive_atm())
    assert built.ok, built.error
    world_dir = (tmp_path / "permissive" / "sandbox" / "work" / "out" / "world")
    record = json.loads((world_dir / "answer" / "institution.json").read_text())
    assert record["sha256"] == _permissive_atm().sha256()
    assert record["profile"] == _permissive_atm().to_dict()


def test_parent_recheck_catches_a_script_that_bypasses_the_profile(tmp_path):
    script = _script(tmp_path, "bypass", BYPASS)
    for run in (run_example, run_build):
        result = run(script, tmp_path / run.__name__, institution=Profile.default())
        assert not result.ok
        assert result.error.startswith(INSTITUTION_ERROR_PREFIX)


def _write(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _world_dir(tmp_path: Path, *, ctype="individual", account_customer="C1", code="ATM_WITHDRAWAL",
               amount="100.00") -> Path:
    obs = tmp_path / "observable"
    obs.mkdir(parents=True)
    _write(obs / "customers.csv", ["customer_id", "type"], [["C1", ctype]])
    _write(obs / "accounts.csv", ["account_id", "customer_id"], [["A1", account_customer]])
    _write(obs / "transactions.csv", ["txn_id", "account_id", "ts", "amount", "code", "channel"],
           [["T1", "A1", "2025-01-13 10:00:00", amount, code, "ATM"]])
    return tmp_path


def test_recheck_passes_a_clean_export(tmp_path):
    assert recheck(_world_dir(tmp_path), Profile.default()) == []


@pytest.mark.parametrize("kwargs, needle", [
    ({"ctype": "trust"}, "trust"),
    ({"account_customer": "C9"}, "C9"),
    ({"code": "STRUCTURED"}, "STRUCTURED"),
    ({"amount": "1000.01"}, "a day"),
])
def test_recheck_fails_on_what_the_script_controls(tmp_path, kwargs, needle):
    problems = recheck(_world_dir(tmp_path, **kwargs), Profile.default())
    assert problems and all(p.startswith(INSTITUTION_ERROR_PREFIX) for p in problems)
    assert needle in problems[0]


def test_detector_sandbox_gets_no_profile(tmp_path, monkeypatch):
    from redflag_sim.detect import runner

    seen = []
    real = runner.run_script

    def spy(*args, **kwargs):
        seen.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(runner, "run_script", spy)
    script = _script(tmp_path, "two_atm", TWO_ATM)
    run = run_example(script, tmp_path / "run", institution=_permissive_atm())
    sql = tmp_path / "detector.sql"
    sql.write_text("SELECT [a.customer_id] AS customer_ids, [t.account_id] AS account_ids, [t.txn_id] AS txn_ids, "
                   "t.ts AS window_start, t.ts AS window_end, 'x' AS explanation "
                   "FROM transactions t JOIN accounts a USING (account_id)")
    runner.run_detector(sql, run.observable_dir, flag_id="f")
    assert seen
    for kwargs in seen:
        assert "institution.json" not in (kwargs.get("inputs") or {})
        assert "institution.json" not in (kwargs.get("files") or {})
    assert not list(run.observable_dir.glob("*institution*"))


def test_background_worlds_follow_the_active_profile(tmp_path, monkeypatch):
    from redflag_sim.stage_a.tools import (
        BACKGROUND_DIR,
        background_worlds,
        ensure_background,
    )

    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c not in ("WIRE_OUT", "ATM_WITHDRAWAL")]
    path = tmp_path / "institution.yaml"
    save_profile(Profile.from_dict(data), path)
    monkeypatch.setenv(INSTITUTION_ENV, str(path))
    for observable in background_worlds(tmp_path / "bg", seeds=(1, 2)):
        codes = {row["code"] for row in csv.DictReader((observable / "transactions.csv").open())}
        assert not codes & {"WIRE_OUT", "ATM_WITHDRAWAL"}

    workspace = tmp_path / "ws"
    observable = ensure_background(workspace)
    codes = {row["code"] for row in csv.DictReader((observable / "transactions.csv").open())}
    assert "ATM_WITHDRAWAL" not in codes
    monkeypatch.delenv(INSTITUTION_ENV)
    observable = ensure_background(workspace)  # the profile changed: rebuilt
    codes = {row["code"] for row in csv.DictReader((observable / "transactions.csv").open())}
    assert "ATM_WITHDRAWAL" in codes
    assert (workspace / BACKGROUND_DIR / ".institution.sha256").read_text() == Profile.default().sha256()
