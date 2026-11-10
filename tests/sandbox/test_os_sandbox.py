"""The macOS Seatbelt sandbox: no network, writes only to the run root, limited reads (R33)."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

from redflag_sim.detect import run_detector
from redflag_sim.sandbox import (
    SCRIPT_IMPORTS,
    SandboxUnavailable,
    run_script,
    sandbox_mode,
    seatbelt,
)
from redflag_sim.sandbox import runner as sandbox_runner

REPO = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or not seatbelt.available(), reason="needs macOS sandbox-exec"
)



@pytest.fixture(autouse=True)
def _seatbelt(monkeypatch):
    """These tests are about the OS layer, whatever mode the developer shell selects."""
    monkeypatch.setenv(sandbox_runner.SANDBOX_ENV, "seatbelt")
    monkeypatch.delenv(sandbox_runner.UNTRUSTED_ENV, raising=False)


PROBE = '''
import json, os, socket, sys
results = {}
def attempt(name, fn):
    try:
        fn()
        results[name] = "allowed"
    except OSError as exc:
        results[name] = type(exc).__name__
def connect():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(3)
    s.connect(("1.1.1.1", 443))
def resolve():
    socket.getaddrinfo("example.com", 443)
def read(path):
    return lambda: open(path).read()
def write(path):
    return lambda: open(path, "w").write("x")
attempt("connect", connect)
attempt("resolve", resolve)
for key, path in json.loads(open("targets.json").read()).items():
    attempt(key, read(path) if key.startswith("read") else write(path))
attempt("write_own_out", write("out/ok.txt"))
open("out/results.json", "w").write(json.dumps(results))
'''


@pytest.fixture
def outside(tmp_path_factory):
    """A file outside the run root, in the user's temp dir (like another run's answer key)."""
    d = Path(tempfile.mkdtemp(prefix="redflag-other-run-"))
    (d / "evidence.csv").write_text("txn_id,tag\nsecret,rf\n")
    yield d
    for f in d.iterdir():
        f.unlink()
    d.rmdir()


def _probe(tmp_path: Path, targets: dict[str, str]) -> dict[str, str]:
    script = tmp_path / "probe.py"
    script.write_text(PROBE)
    config = tmp_path / "targets.json"
    config.write_text(json.dumps(targets))
    result = run_script(
        script, files={"targets.json": config}, root=tmp_path / "run",
        allowed_imports=SCRIPT_IMPORTS | {"socket", "os", "sys"},
    )
    assert result.ok, result.stderr
    return json.loads(result.outputs["results.json"].read_text())


def test_default_mode_on_macos_is_seatbelt(monkeypatch) -> None:
    monkeypatch.delenv(sandbox_runner.SANDBOX_ENV, raising=False)

    assert sandbox_mode() == "seatbelt"


def test_no_network(tmp_path: Path) -> None:
    results = _probe(tmp_path, {})

    assert results["connect"] != "allowed"
    assert results["resolve"] != "allowed"
    assert results["write_own_out"] == "allowed"


def test_reads_and_writes_outside_the_run_are_denied(tmp_path: Path, outside: Path) -> None:
    app_db = Path.home() / "Library" / "Application Support"
    (Path.home() / "redflag-sandbox-probe.txt").unlink(missing_ok=True)
    results = _probe(tmp_path, {
        "read_other_card_detector": str(REPO / "cards" / "rf_funnel_account" / "detector.sql"),
        "read_repo_env": str(REPO / "pyproject.toml"),
        "read_other_run": str(outside / "evidence.csv"),
        "read_app_data": str(app_db),
        "write_outside": str(outside / "planted.txt"),
        "write_home": str(Path.home() / "redflag-sandbox-probe.txt"),
    })

    for key in ("read_other_card_detector", "read_repo_env", "read_other_run", "write_outside", "write_home"):
        assert results[key] == "PermissionError", (key, results[key])
    assert results["read_app_data"] != "allowed"
    assert not (outside / "planted.txt").exists()
    assert not (Path.home() / "redflag-sandbox-probe.txt").exists()


def test_duckdb_detector_still_runs(tmp_path: Path) -> None:
    from redflag_sim.world import World
    from redflag_sim.world.export import export

    world = World(seed=1)
    c = world.add_customer(occupation="nurse", onboarded="2025-01-01")
    world.open_account(c, opened="2025-01-02", opening_balance=1000)
    world.apply_normal_model(c, start="2025-02-01", end="2025-03-31")
    observable = export(world, tmp_path / "w").observable_dir
    detector = tmp_path / "detector.sql"
    detector.write_text(
        "SELECT [a.customer_id] AS customer_ids, [t.account_id] AS account_ids, [t.txn_id] AS txn_ids,"
        " t.ts AS window_start, t.ts AS window_end, 'x' AS explanation"
        " FROM transactions t JOIN accounts a ON a.account_id = t.account_id WHERE t.code = 'PAYROLL'"
    )

    result = run_detector(detector, observable, flag_id="rf_x")

    assert result.ok, result.error
    assert result.fired


def test_profile_uses_resolved_paths(tmp_path: Path) -> None:
    text = seatbelt.profile(tmp_path)

    assert str(tmp_path.resolve()) in text
    assert "(deny network*)" in text
    assert text.index("(deny file-read*") < text.index(f'(allow file-read* (subpath "{tmp_path.resolve()}"))')


def test_missing_sandbox_exec_fails_closed(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv(sandbox_runner.SANDBOX_ENV, raising=False)
    monkeypatch.setattr(seatbelt, "available", lambda: False)
    script = tmp_path / "s.py"
    script.write_text("print('hi')\n")

    with pytest.raises(SandboxUnavailable, match="sandbox-exec"):
        run_script(script, root=tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_guard_mode_is_refused_for_untrusted_input(monkeypatch, tmp_path: Path) -> None:
    script = tmp_path / "s.py"
    script.write_text("print('hi')\n")
    monkeypatch.setenv(sandbox_runner.SANDBOX_ENV, "guard")

    assert run_script(script, root=tmp_path / "dev").ok  # developer opt-in
    monkeypatch.setenv(sandbox_runner.UNTRUSTED_ENV, "1")
    with pytest.raises(SandboxUnavailable, match="requires the OS sandbox"):
        run_script(script, root=tmp_path / "untrusted")


def test_unknown_mode_is_refused(monkeypatch) -> None:
    monkeypatch.setenv(sandbox_runner.SANDBOX_ENV, "docker")

    with pytest.raises(SandboxUnavailable, match="docker"):
        sandbox_mode()
