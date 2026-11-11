"""``redflag-sim app``: start the locked-down local app and open the browser (R34, R36).

v1 is started from the command line only (no double-click launcher or app bundle).

0. On first use, if no API key is stored for the configured model's provider and the
   terminal is interactive, ask for one (hidden input) and save it in the Keychain.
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

import fcntl
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from redflag_sim.app import jobs, keys, security
from redflag_sim.app.stamp import STAMP_ENV, code_stamp
from redflag_sim.app.store import HOME_ENV, AppPaths

HOST = "127.0.0.1"
MAX_UPLOAD_MB = 25
HOME_PAGE = Path(__file__).with_name("ui") / "Home.py"
STATE_FILE = "app.json"
LOG_DIR = "logs"
LOG_FILE = "app.log"
LOCK_FILE = "app.lock"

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
    #: Held (flock) for the instance's lifetime, so only one launcher runs per data directory.
    lock: IO[str] | None = field(default=None, repr=False)
    log: AppLog | None = field(default=None, repr=False)

    def stop(self) -> None:
        for proc in (self.streamlit, self.worker):
            if proc is not None:
                _terminate(proc)
        if self.lock is not None:
            self.lock.close()
            self.lock = None
        if self.log is not None:
            self.log.close()
            self.log = None


def _terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


def _acquire_lock(home: Path) -> IO[str] | None:
    """The single-instance lock, or None when another launcher holds it."""
    handle = (home / LOCK_FILE).open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


class AppLog:
    """Copies the app's process output to the Terminal and to ``<home>/logs/app.log``.

    The pages hide error details (``showErrorDetails = "none"``), so this file is where a
    page error's traceback can be found. The previous launch's log is kept as ``app.log.1``.
    """

    def __init__(self, home: Path) -> None:
        directory = home / LOG_DIR
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(0o700)
        self.path = directory / LOG_FILE
        if self.path.exists():
            self.path.replace(directory / f"{LOG_FILE}.1")
        self._file = self.path.open("a", encoding="utf-8", buffering=1)
        self._lock = threading.Lock()

    def write(self, source: str, line: str) -> None:
        with self._lock:
            sys.stderr.write(line)
            if not self._file.closed:  # output can still arrive while the app shuts down
                self._file.write(f"[{source}] {line}")

    def follow(self, source: str, proc: subprocess.Popen) -> None:
        """Copy a child's piped output line by line, in a background thread."""

        def pump() -> None:
            assert proc.stdout is not None
            for raw in iter(proc.stdout.readline, b""):
                self.write(source, raw.decode("utf-8", errors="replace"))

        threading.Thread(target=pump, name=f"log-{source}", daemon=True).start()

    def close(self) -> None:
        with self._lock:
            self._file.close()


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


def ask_for_key(paths: AppPaths, *, prompt=None, interactive: bool | None = None) -> str | None:
    """First-run setup: offer to store the API key for the configured model's provider.

    Returns the provider whose key was saved, or None. The key is read without echo,
    goes straight to the Keychain and is never printed or logged. Skipped when a key is
    already stored, the provider has no key (e.g. local models), or stdin is not a terminal.
    """
    import getpass

    from redflag_sim.app.service import Service
    from redflag_sim.stage_a.backends import split_model_spec

    provider, _ = split_model_spec(Service(paths).model())
    if provider not in keys.PROVIDERS or keys.key_status().get(provider):
        return None
    if interactive is None:
        interactive = sys.stdin.isatty()
    if not interactive:
        print(f"No {provider} API key is stored yet; add it under Settings in the app.")
        return None
    prompt = prompt or getpass.getpass
    value = prompt(f"Paste your {provider} API key (hidden; press Enter to skip and add it in Settings): ")
    if not value or not value.strip():
        return None
    keys.set_key(provider, value)
    print(f"Saved the {provider} key in your Keychain.")
    return provider


def launch(*, open_browser: bool = True, block: bool = True, paths: AppPaths | None = None,
           startup_timeout: float = 60.0, ask_key: bool = False) -> Instance:
    paths = paths or AppPaths.default()
    paths.ensure()
    lock = _acquire_lock(paths.home)
    if lock is None:  # another launcher owns this data directory: wait for it, then reuse it
        deadline = time.time() + startup_timeout
        while (existing := running_instance(paths.home)) is None:
            if time.time() > deadline:
                raise RuntimeError("Another copy of the app is starting but did not come up; try again.")
            time.sleep(0.25)
        if open_browser:
            webbrowser.open(existing)
        print("The app is already running; opened it in your browser.")
        return Instance(existing)

    if ask_key:
        ask_for_key(paths)
    port, token = free_port(), security.new_token()
    url = app_url(port, token)
    write_config(paths.home, port)

    from redflag_sim.app.service import Service

    Service(paths).recover_jobs()
    worker_env = keys.worker_env()
    log = AppLog(paths.home)
    worker = jobs.start_worker(paths.home, worker_env, capture=True)
    log.follow("worker", worker)
    env = {**os.environ, security.TOKEN_ENV: token, security.PORT_ENV: str(port), HOME_ENV: str(paths.home),
           STAMP_ENV: code_stamp()}
    for name in keys.PROVIDERS.values():
        env.pop(name, None)  # the pages never need model keys
    streamlit = subprocess.Popen(streamlit_command(port), cwd=paths.home, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 start_new_session=True)
    log.follow("streamlit", streamlit)
    instance = Instance(url, streamlit, worker, lock, log)
    deadline = time.time() + startup_timeout
    while not _healthy(port):
        if streamlit.poll() is not None or time.time() > deadline:
            instance.stop()
            raise RuntimeError("The app did not start; the messages above say why.")
        time.sleep(0.25)
    _write_state(paths.home, port=port, url=url, pid=os.getpid())
    if open_browser:
        webbrowser.open(url)
    print(f"Red flag workbench is running at http://{HOST}:{port}/ (press Ctrl+C here to stop it).")
    print(f"Log: {log.path}")
    if not block:
        return instance

    def _stop(signum, frame):  # closing the Terminal window sends SIGHUP
        raise SystemExit(0)

    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, _stop)
    try:
        while streamlit.poll() is None:
            if instance.worker is not None and instance.worker.poll() is not None:
                print("The job worker stopped; restarting it.", file=sys.stderr)
                Service(paths).recover_jobs()
                instance.worker = jobs.start_worker(paths.home, worker_env, capture=True)
                log.follow("worker", instance.worker)
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        instance.stop()
        (paths.home / STATE_FILE).unlink(missing_ok=True)
    return instance
