"""Sandbox mode selection and fail-closed behavior (runs on every platform)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from redflag_sim.sandbox import SandboxUnavailable, run_script, sandbox_mode, seatbelt
from redflag_sim.sandbox import runner as sandbox_runner


@pytest.fixture
def script(tmp_path: Path) -> Path:
    path = tmp_path / "s.py"
    path.write_text("print('hi')\n")
    return path


def test_default_mode_follows_the_platform(monkeypatch) -> None:
    monkeypatch.delenv(sandbox_runner.SANDBOX_ENV, raising=False)

    assert sandbox_mode() == ("seatbelt" if sys.platform == "darwin" else "guard")


def test_missing_sandbox_exec_fails_closed_for_untrusted_input(monkeypatch, tmp_path: Path, script: Path) -> None:
    monkeypatch.setenv(sandbox_runner.SANDBOX_ENV, "seatbelt")
    monkeypatch.setenv(sandbox_runner.UNTRUSTED_ENV, "1")
    monkeypatch.setattr(seatbelt, "available", lambda: False)

    with pytest.raises(SandboxUnavailable, match="sandbox-exec"):
        run_script(script, root=tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_default_mode_with_untrusted_input_never_runs_unsandboxed(monkeypatch, tmp_path: Path, script: Path) -> None:
    monkeypatch.delenv(sandbox_runner.SANDBOX_ENV, raising=False)
    monkeypatch.setenv(sandbox_runner.UNTRUSTED_ENV, "1")
    monkeypatch.setattr(seatbelt, "available", lambda: False)

    with pytest.raises(SandboxUnavailable):
        run_script(script, root=tmp_path / "run")


def test_guard_mode_is_refused_for_untrusted_input(monkeypatch, tmp_path: Path, script: Path) -> None:
    monkeypatch.setenv(sandbox_runner.SANDBOX_ENV, "guard")
    monkeypatch.delenv(sandbox_runner.UNTRUSTED_ENV, raising=False)

    assert run_script(script, root=tmp_path / "dev").ok  # developer opt-in
    monkeypatch.setenv(sandbox_runner.UNTRUSTED_ENV, "1")
    with pytest.raises(SandboxUnavailable, match="requires the OS sandbox"):
        run_script(script, root=tmp_path / "untrusted")


def test_unknown_mode_is_refused(monkeypatch) -> None:
    monkeypatch.setenv(sandbox_runner.SANDBOX_ENV, "docker")

    with pytest.raises(SandboxUnavailable, match="docker"):
        sandbox_mode()


def test_symlink_inputs_are_refused(tmp_path: Path, script: Path) -> None:
    target = tmp_path / "secret.txt"
    target.write_text("x")
    link = tmp_path / "input.csv"
    link.symlink_to(target)

    with pytest.raises(ValueError, match="symbolic link"):
        run_script(script, inputs={"input.csv": link}, root=tmp_path / "run")
