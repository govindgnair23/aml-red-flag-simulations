"""The launcher: free port on 127.0.0.1, locked-down Streamlit config, token URL, single instance."""

from __future__ import annotations

import subprocess
import sys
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

        again = launcher.launch(open_browser=False, block=False, paths=paths)

        assert again.url == instance.url and again.streamlit is None and again.worker is None
    finally:
        instance.stop()
        (paths.home / launcher.STATE_FILE).unlink(missing_ok=True)
    assert launcher.running_instance(paths.home) is None
