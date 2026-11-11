"""Run model-written Python in a subprocess with a timeout and an import allowlist.

Layout of a run (``root`` is a fresh temporary directory unless given)::

    root/boot.py           import guard + runpy
    root/work/             cwd; the script and any extra files are copied here
    root/work/inputs/      read-only copies of the inputs
    root/work/out/         anything the script writes here is returned in ``outputs``

The child gets ``python -I`` (no PYTHONPATH, user site or cwd on sys.path) and a
minimal environment, so API keys never reach model-written code.

Isolation mode (``REDFLAG_SIM_SANDBOX``):

- ``seatbelt`` (alias ``os``; the default on macOS): the child runs under a generated
  ``sandbox-exec`` profile (``seatbelt``): no network, writes only under ``root``,
  no reads under ``$HOME`` or the temp dir except the run root, the venv, base Python
  and the package. The import guard stays as a second layer. If ``sandbox-exec`` is
  missing or broken, runs **fail closed** with ``SandboxUnavailable``.
- ``guard``: the import guard only. Not a security boundary; developer use with our
  own prompts. Refused while untrusted input is being processed
  (``REDFLAG_SIM_UNTRUSTED=1``, set by the app's job worker).
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from redflag_sim.sandbox import seatbelt

STDLIB_SAFE = frozenset({
    "__future__", "abc", "bisect", "calendar", "collections", "copy", "csv", "dataclasses",
    "datetime", "decimal", "enum", "fractions", "functools", "hashlib", "heapq", "itertools",
    "json", "math", "operator", "pathlib", "random", "re", "statistics", "string", "textwrap",
    "time", "typing", "zoneinfo",
})
#: What a detector may import.
DETECTOR_IMPORTS = STDLIB_SAFE | {"duckdb", "pandas", "numpy", "networkx"}
#: What an example or episode script may import: detectors' set plus the world core.
SCRIPT_IMPORTS = DETECTOR_IMPORTS | {"redflag_sim.world"}

DEFAULT_TIMEOUT = 60.0
_BOOTSTRAP = Path(__file__).with_name("_bootstrap.py")
SANDBOX_ENV = "REDFLAG_SIM_SANDBOX"
UNTRUSTED_ENV = "REDFLAG_SIM_UNTRUSTED"
MODES = ("seatbelt", "guard")


class SandboxUnavailable(RuntimeError):
    """The required OS sandbox cannot be used, so model-written code is not run."""


def sandbox_mode() -> str:
    """The configured isolation mode (``seatbelt`` on macOS unless set)."""
    raw = os.environ.get(SANDBOX_ENV, "").strip().lower()
    if not raw:
        return "seatbelt" if sys.platform == "darwin" else "guard"
    mode = "seatbelt" if raw == "os" else raw
    if mode not in MODES:
        raise SandboxUnavailable(f"{SANDBOX_ENV}={raw!r}; expected one of {MODES} (or 'os')")
    return mode


def untrusted_input() -> bool:
    return os.environ.get(UNTRUSTED_ENV, "") == "1"


def check_sandbox() -> str:
    """The mode to use, raising ``SandboxUnavailable`` instead of degrading silently."""
    mode = sandbox_mode()
    if mode == "seatbelt" and not seatbelt.available():
        raise SandboxUnavailable(
            "The macOS sandbox (sandbox-exec) is not available, so model-written code will not run. "
            f"Developers working only with their own prompts can set {SANDBOX_ENV}=guard."
        )
    if mode == "guard" and untrusted_input():
        raise SandboxUnavailable(
            "Pasted or uploaded text is being processed, which requires the OS sandbox; "
            f"{SANDBOX_ENV}=guard is not allowed here."
        )
    return mode


@dataclass(frozen=True)
class SandboxResult:
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    workdir: Path
    #: The run's root directory. The caller owns it (and deletes it when done).
    root: Path
    outputs: dict[str, Path] = field(default_factory=dict)
    #: Set when the run broke a sandbox rule detected afterwards (e.g. it created a symlink).
    violation: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.violation

    @property
    def error(self) -> str:
        """The exception that ended the run, without the stack ("" when ok)."""
        if self.violation:
            return self.violation
        if self.timed_out:
            return "timed out"
        if self.ok:
            return ""
        lines = self.stderr.rstrip().splitlines()
        starts = [i for i, line in enumerate(lines) if line.startswith("Traceback (most recent call last)")]
        if starts:
            tail = lines[starts[-1] + 1 :]
            header = next((i for i, line in enumerate(tail) if not line.startswith(" ")), None)
            if header is not None:
                return "\n".join(tail[header:]).strip()
        return lines[-1] if lines else f"exit code {self.returncode}"


def run_script(
    script: Path | str,
    *,
    inputs: dict[str, Path] | None = None,
    files: dict[str, Path] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    allowed_imports: frozenset[str] = SCRIPT_IMPORTS,
    root: Path | None = None,
) -> SandboxResult:
    """Run ``script`` in a subprocess and return its captured result.

    ``inputs`` are copied read-only into ``work/inputs/``; ``files`` (e.g. a detector
    module the script imports) are copied into ``work/`` and are import-checked
    like the script itself. Without ``root`` a temporary directory is created; the
    caller owns it (``SandboxResult.root``).
    """
    mode = check_sandbox()
    root = Path(root) if root is not None else Path(tempfile.mkdtemp(prefix="redflag-sandbox-"))
    root = root.resolve()
    work = root / "work"
    out = work / "out"
    inputs_dir = work / "inputs"
    for directory in (out, inputs_dir, root / "tmp"):
        directory.mkdir(parents=True, exist_ok=True)

    for source in [script, *(files or {}).values(), *(inputs or {}).values()]:
        if Path(source).is_symlink():
            raise ValueError(f"refusing to copy a symbolic link into the sandbox: {source}")
    script_path = work / Path(script).name
    shutil.copyfile(script, script_path)
    for name, source in (files or {}).items():
        shutil.copyfile(source, work / name)
    for name, source in (inputs or {}).items():
        target = inputs_dir / name
        shutil.copyfile(source, target)
        target.chmod(0o444)
    shutil.copyfile(_BOOTSTRAP, root / "boot.py")

    config = json.dumps({
        "allowed": sorted(allowed_imports),
        "work": str(work) + os.sep,
        "script": str(script_path),
    })
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(work),
        "TMPDIR": str(root / "tmp"),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    command = [sys.executable, "-I", str(root / "boot.py"), config]
    if mode == "seatbelt":
        command = seatbelt.wrap(command, seatbelt.profile(root))
    proc = subprocess.Popen(
        command,
        cwd=work,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        stdout, stderr = proc.communicate()
    except BaseException:  # e.g. the worker is being stopped: never leave the child running
        _kill_group(proc)
        proc.wait()
        raise

    violation = _remove_links(root)
    outputs = {} if violation else {
        str(path.relative_to(out)): path for path in sorted(out.rglob("*")) if path.is_file()
    }
    return SandboxResult(
        returncode=None if timed_out else proc.returncode,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        workdir=work,
        root=root,
        outputs=outputs,
        violation=violation,
    )


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:  # the group already exited
        pass


def _remove_links(root: Path) -> str:
    """Delete symlinks the run created, so the unsandboxed parent never follows one."""
    links = [p for p in root.rglob("*") if p.is_symlink()]
    for link in links:
        link.unlink()
    if links:
        return f"the script created {len(links)} symbolic link(s), which the sandbox does not allow"
    return ""
