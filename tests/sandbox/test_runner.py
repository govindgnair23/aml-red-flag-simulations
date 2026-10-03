from __future__ import annotations

import time
from pathlib import Path

import pytest

from redflag_sim.sandbox import run_script


def _script(tmp_path: Path, source: str) -> Path:
    path = tmp_path / "script.py"
    path.write_text(source)
    return path


def test_infinite_loop_is_killed_at_timeout(tmp_path: Path) -> None:
    started = time.monotonic()
    result = run_script(_script(tmp_path, "while True:\n    pass\n"), timeout=1.0)

    assert result.timed_out
    assert not result.ok
    assert time.monotonic() - started < 10


@pytest.mark.parametrize("module", ["socket", "subprocess", "ctypes", "urllib.request"])
def test_disallowed_import_is_blocked(tmp_path: Path, module: str) -> None:
    result = run_script(_script(tmp_path, f"import {module}\n"), timeout=20)

    assert not result.ok
    assert "not allowed in the sandbox" in result.stderr
    assert module.split(".")[0] in result.error


def test_from_import_and_import_module_are_blocked(tmp_path: Path) -> None:
    first = run_script(_script(tmp_path, "from os import system\n"), timeout=20)
    second = run_script(
        _script(tmp_path, "import importlib\nimportlib.import_module('socket')\n"), timeout=20
    )

    assert "not allowed in the sandbox" in first.stderr
    assert "not allowed in the sandbox" in second.stderr


def test_allowed_libraries_can_import_their_own_dependencies(tmp_path: Path) -> None:
    source = "import pandas, duckdb, networkx, numpy\nprint(duckdb.sql('select 41 + 1').fetchone()[0])\n"
    result = run_script(_script(tmp_path, source), timeout=60)

    assert result.ok, result.stderr
    assert result.stdout.strip() == "42"


def test_output_file_is_returned(tmp_path: Path) -> None:
    source = "from pathlib import Path\nPath('out/result.txt').write_text('hello')\n"
    result = run_script(_script(tmp_path, source), timeout=20)

    assert result.ok, result.stderr
    assert result.outputs["result.txt"].read_text() == "hello"


def test_inputs_are_readable_but_not_writable(tmp_path: Path) -> None:
    data = tmp_path / "data.csv"
    data.write_text("a,b\n1,2\n")
    source = (
        "from pathlib import Path\n"
        "print(Path('inputs/data.csv').read_text().splitlines()[1])\n"
        "Path('inputs/data.csv').write_text('tampered')\n"
    )
    result = run_script(_script(tmp_path, source), inputs={"data.csv": data}, timeout=20)

    assert result.stdout.strip() == "1,2"
    assert not result.ok
    assert "PermissionError" in result.stderr
    assert data.read_text() == "a,b\n1,2\n"


def test_exception_traceback_is_surfaced(tmp_path: Path) -> None:
    result = run_script(_script(tmp_path, "def f():\n    raise ValueError('boom')\nf()\n"), timeout=20)

    assert not result.ok
    assert not result.timed_out
    assert "ValueError: boom" in result.error
    assert "line 2" in result.stderr


def test_secrets_are_not_passed_to_the_sandbox(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    result = run_script(
        _script(tmp_path, "import os\nprint('OPENAI_API_KEY' in os.environ)\n"),
        timeout=20,
        allowed_imports=frozenset({"os"}),
    )

    assert result.ok, result.stderr
    assert result.stdout.strip() == "False"


def test_world_scripts_can_use_the_world_core(tmp_path: Path) -> None:
    source = (
        "from redflag_sim.world import World\n"
        "w = World(seed=1)\n"
        "c = w.add_customer(occupation='nurse', onboarded='2025-01-01')\n"
        "print(c.customer_id)\n"
    )
    result = run_script(_script(tmp_path, source), timeout=30)

    assert result.ok, result.stderr
    assert len(result.stdout.strip()) == 10
