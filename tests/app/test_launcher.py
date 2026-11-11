"""The launcher: free port on 127.0.0.1, locked-down Streamlit config, token URL, single instance."""

from __future__ import annotations

import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

import pytest

from redflag_sim.app import launcher
from redflag_sim.app.store import AppPaths


def test_free_port_is_local_and_usable() -> None:
    port = launcher.free_port()

    assert 1024 < port < 65536


def test_config_is_locked_down(tmp_path: Path) -> None:
    config = tomllib.loads(launcher.write_config(tmp_path, 8123).read_text())

    assert config["server"]["address"] == "127.0.0.1"
    assert config["server"]["port"] == 8123 and config["server"]["headless"] is True
    assert config["server"]["enableXsrfProtection"] is True and config["server"]["enableCORS"] is True
    assert config["server"]["maxUploadSize"] == launcher.MAX_UPLOAD_MB
    assert config["browser"]["gatherUsageStats"] is False


def test_command_binds_127_0_0_1_and_disables_telemetry() -> None:
    cmd = launcher.streamlit_command(8123)

    assert cmd[cmd.index("--server.address") + 1] == "127.0.0.1"
    assert cmd[cmd.index("--browser.gatherUsageStats") + 1] == "false"
    assert cmd[cmd.index("--server.enableXsrfProtection") + 1] == "true"
    assert Path(cmd[cmd.index("run") + 1]).name == "Home.py"


def test_url_carries_the_token() -> None:
    assert launcher.app_url(8123, "abc") == "http://127.0.0.1:8123/?token=abc"


@pytest.mark.skipif(sys.platform != "darwin", reason="uses lsof as on macOS")
def test_real_launch_binds_only_localhost_and_second_launch_reuses_it(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path / "home")
    instance = launcher.launch(open_browser=False, block=False, paths=paths)
    try:
        port = int(instance.url.split(":")[2].split("/")[0])
        assert "token=" in instance.url
        listening = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], capture_output=True,
                                   text=True, check=False).stdout
        addresses = {line.split()[8] for line in listening.splitlines()[1:]}
        assert addresses == {f"127.0.0.1:{port}"}, listening
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=5) as r:
            assert r.status == 200
        assert (paths.home / ".streamlit" / "config.toml").is_file()
        log = paths.home / launcher.LOG_DIR / launcher.LOG_FILE
        deadline = time.time() + 10
        while "[streamlit]" not in log.read_text() and time.time() < deadline:
            time.sleep(0.2)
        assert "[streamlit]" in log.read_text()  # page errors' tracebacks land here

        again = launcher.launch(open_browser=False, block=False, paths=paths)

        assert again.url == instance.url and again.streamlit is None and again.worker is None
    finally:
        instance.stop()
        (paths.home / launcher.STATE_FILE).unlink(missing_ok=True)
    assert launcher.running_instance(paths.home) is None


@pytest.fixture
def default_model(monkeypatch):
    monkeypatch.delenv("REDFLAG_SIM_MODEL", raising=False)  # the default is an OpenAI model


def test_first_run_key_prompt_saves_to_the_keychain_and_never_prints(
    tmp_path: Path, memory_keyring, capsys, default_model
) -> None:
    paths = AppPaths(tmp_path / "home")
    secret = "sk-test-prompted-0123456789"

    saved = launcher.ask_for_key(paths, prompt=lambda _: secret, interactive=True)

    assert saved == "openai"
    assert memory_keyring.store[("redflag-sim", "OPENAI_API_KEY")] == secret
    assert secret not in capsys.readouterr().out
    # Already stored: no second prompt.
    assert launcher.ask_for_key(paths, prompt=lambda _: pytest.fail("asked again"), interactive=True) is None


def test_key_prompt_is_skipped_when_not_interactive_or_empty(
    tmp_path: Path, memory_keyring, capsys, default_model
) -> None:
    paths = AppPaths(tmp_path / "home")

    assert launcher.ask_for_key(paths, prompt=lambda _: pytest.fail("prompted"), interactive=False) is None
    assert "Settings" in capsys.readouterr().out
    assert launcher.ask_for_key(paths, prompt=lambda _: "   ", interactive=True) is None
    assert memory_keyring.store == {}


def test_app_log_keeps_the_previous_launch_and_copies_lines(tmp_path: Path, capsys) -> None:
    first = launcher.AppLog(tmp_path)
    first.write("streamlit", "first launch\n")
    first.close()
    first.write("worker", "after close is ignored\n")

    second = launcher.AppLog(tmp_path)
    second.write("worker", "Traceback (most recent call last): ...\n")
    second.close()

    logs = tmp_path / launcher.LOG_DIR
    assert (logs / "app.log.1").read_text() == "[streamlit] first launch\n"
    assert (logs / "app.log").read_text() == "[worker] Traceback (most recent call last): ...\n"
    assert oct(logs.stat().st_mode & 0o777) == "0o700"
    assert "first launch" in capsys.readouterr().err
