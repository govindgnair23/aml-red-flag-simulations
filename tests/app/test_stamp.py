"""Code updated while the app runs: ask for a restart instead of failing with an ImportError."""

from __future__ import annotations

import os
from pathlib import Path

from redflag_sim.app.stamp import STAMP_ENV, code_changed, code_stamp


def test_stamp_changes_when_a_module_changes(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    before = code_stamp(tmp_path)

    os.utime(tmp_path / "a.py", ns=(1, 10**18))  # an edit later than anything else
    after_edit = code_stamp(tmp_path)
    (tmp_path / "b.py").write_text("y = 2\n")

    assert before != after_edit != code_stamp(tmp_path)
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "c.py").write_text("")
    assert code_stamp(tmp_path).startswith("2-")  # caches are ignored


def test_code_changed_compares_with_the_launch_stamp(monkeypatch) -> None:
    monkeypatch.delenv(STAMP_ENV, raising=False)
    assert not code_changed()  # not started by the launcher: nothing to compare
    monkeypatch.setenv(STAMP_ENV, code_stamp())
    assert not code_changed()
    monkeypatch.setenv(STAMP_ENV, "0-0")
    assert code_changed()
