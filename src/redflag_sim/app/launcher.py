"""``redflag-sim app``: start the locked-down local app and open the browser (R34, R36).

1. If an instance is already running for this data directory, open its URL and stop.
2. Pick a free port on 127.0.0.1 and a fresh launch token.
3. Write ``<home>/.streamlit/config.toml`` (127.0.0.1 only, headless, XSRF and CORS
   protection on, no usage statistics, capped uploads); the same settings are also
   passed on the command line, which takes precedence.
4. Mark jobs left running by a previous crash as failed, then start the job worker with
   the model keys from the Keychain in its environment only.
5. Start Streamlit with the token in its environment, wait for it, and open
   ``http://127.0.0.1:<port>/?token=<token>``.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from redflag_sim.app import jobs, keys, security
from redflag_sim.app.store import HOME_ENV, AppPaths

HOST = "127.0.0.1"
MAX_UPLOAD_MB = 25
HOME_PAGE = Path(__file__).with_name("ui") / "Home.py"
STATE_FILE = "app.json"

CONFIG = """# Written by `redflag-sim app` at every launch. Do not edit; it is replaced.
[server]
address = "{host}"
port = {port}
headless = true
enableXsrfProtection = true
enableCORS = true
maxUploadSize = {upload}
runOnSave = false
fileWatcherType = "none"

[browser]
gatherUsageStats = false
serverAddress = "{host}"
serverPort = {port}

[client]
showErrorDetails = "none"
toolbarMode = "minimal"
"""


@dataclass
class Instance:
    url: str
    streamlit: subprocess.Popen | None = None
    worker: subprocess.Popen | None = None

    def stop(self) -> None:
        for proc in (self.streamlit, self.worker):
            if proc is not None and proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def app_url(port: int, token: str) -> str:
    return f"http://{HOST}:{port}/?token={token}"


def write_config(home: Path, port: int) -> Path:
    path = home / ".streamlit" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CONFIG.format(host=HOST, port=port, upload=MAX_UPLOAD_MB), encoding="utf-8")
    return path


def streamlit_command(port: int) -> list[str]:
    return [
        sys.executable, "-m", "streamlit", "run", str(HOME_PAGE),
        "--server.address", HOST,
        "--server.port", str(port),
        "--server.headless", "true",
        "--server.enableXsrfProtection", "true",
        "--server.enableCORS", "true",
        "--server.maxUploadSize", str(MAX_UPLOAD_MB),
        "--browser.gatherUsageStats", "false",
    ]


def _healthy(port: int, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/_stcore/health", timeout=timeout) as response:
            return response.status == 200
    except OSError:
        return False


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def running_instance(home: Path) -> str | None:
    """The URL of an app already running for this data directory, if any."""
    path = home / STATE_FILE
    try:
        state = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if _alive(state.get("pid", -1)) and _healthy(state.get("port", 0)):
        return state["url"]
    return None


def _write_state(home: Path, *, port: int, url: str, pid: int) -> None:
    path = home / STATE_FILE
    path.write_text(json.dumps({"pid": pid, "port": port, "url": url}))
    path.chmod(0o600)


def launch(*, open_browser: bool = True, block: bool = True, paths: AppPaths | None = None,
           startup_timeout: float = 60.0) -> Instance:
    paths = paths or AppPaths.default()
    paths.ensure()
    existing = running_instance(paths.home)
    if existing:
        if open_browser:
            webbrowser.open(existing)
        print("The app is already running; opened it in your browser.")
        return Instance(existing)

    port, token = free_port(), security.new_token()
    url = app_url(port, token)
    write_config(paths.home, port)

    from redflag_sim.app.service import Service

    Service(paths).recover_jobs()
    worker = jobs.start_worker(paths.home, keys.worker_env())
    env = {**os.environ, security.TOKEN_ENV: token, security.PORT_ENV: str(port), HOME_ENV: str(paths.home)}
    for name in keys.PROVIDERS.values():
        env.pop(name, None)  # the pages never need model keys
    streamlit = subprocess.Popen(streamlit_command(port), cwd=paths.home, env=env, stdin=subprocess.DEVNULL,
                                 start_new_session=True)
    instance = Instance(url, streamlit, worker)
    deadline = time.time() + startup_timeout
    while not _healthy(port):
        if streamlit.poll() is not None or time.time() > deadline:
            instance.stop()
            raise RuntimeError("The app did not start. Run `uv run redflag-sim app` in a terminal to see why.")
        time.sleep(0.25)
    _write_state(paths.home, port=port, url=url, pid=os.getpid())
    if open_browser:
        webbrowser.open(url)
    print(f"Red flag workbench is running at http://{HOST}:{port}/ (close this window to stop it).")
    if not block:
        return instance

    def _stop(signum, frame):  # closing the Terminal window sends SIGHUP
        raise SystemExit(0)

    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, _stop)
    try:
        streamlit.wait()
    except KeyboardInterrupt:
        pass
    finally:
        instance.stop()
        (paths.home / STATE_FILE).unlink(missing_ok=True)
    return instance
