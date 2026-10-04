"""Run model-written Python in a subprocess with a timeout and an import allowlist.

Layout of a run (``root`` is a fresh temporary directory unless given)::

    root/boot.py           import guard + runpy
    root/work/             cwd; the script and any extra files are copied here
    root/work/inputs/      read-only copies of the inputs
    root/work/out/         anything the script writes here is returned in ``outputs``

The child gets ``python -I`` (no PYTHONPATH, user site or cwd on sys.path) and a
minimal environment, so API keys never reach model-written code. Not a security
boundary: fine for local development with our own prompts, revisit before
running untrusted inputs.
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

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    @property
    def error(self) -> str:
        """The exception that ended the run, without the stack ("" when ok)."""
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
    root = Path(root) if root is not None else Path(tempfile.mkdtemp(prefix="redflag-sandbox-"))
    root = root.resolve()
    work = root / "work"
    out = work / "out"
    inputs_dir = work / "inputs"
    for directory in (out, inputs_dir, root / "tmp"):
        directory.mkdir(parents=True, exist_ok=True)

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
    proc = subprocess.Popen(
        [sys.executable, "-I", str(root / "boot.py"), config],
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
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:  # the group exited between the timeout and the kill
            pass
        stdout, stderr = proc.communicate()

    outputs = {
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
    )
