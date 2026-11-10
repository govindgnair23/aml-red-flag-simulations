"""macOS Seatbelt (``sandbox-exec``) profile for model-written code.

The profile starts from ``allow default`` (system libraries, devices and the dynamic
loader keep working) and then:

- denies all network access, executing any program other than Python itself, opening
  URLs or documents through LaunchServices, Apple events, and the Keychain,
  LaunchServices and pasteboard mach services;
- denies file writes everywhere except the run's root (and ``/dev/null``-style devices);
- denies reads under ``$HOME`` and the user's temporary directory, which covers the
  repository, ``cards/`` (other cards' detectors and examples), Stage A work dirs with
  answer keys, the app's data directory, ``.env`` files and keychains;
- re-allows reads of the run's root, the virtual environment, the base Python and the
  installed ``redflag_sim`` package.

Seatbelt matches **resolved** paths (``/var`` is ``/private/var``) and the **last
matching rule wins**, so the allow rules come after the denies. ``sandbox-exec`` is
deprecated by Apple but still shipped and used (e.g. by Codex); if it is missing or
cannot apply a profile, callers fail closed.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"


def _real(path: Path | str) -> str:
    return os.path.realpath(path)


def _quote(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def default_readable() -> list[Path]:
    """What a sandboxed Python needs to read besides its run root."""
    import redflag_sim

    package = Path(redflag_sim.__file__).resolve().parent
    return [Path(sys.prefix), Path(sys.base_prefix), Path(sys.executable).resolve().parent, package]


def denied_roots() -> list[Path]:
    return [Path.home(), Path(tempfile.gettempdir())]


def profile(root: Path, *, readable: list[Path] | None = None, denied: list[Path] | None = None) -> str:
    """The Seatbelt profile for one run rooted at ``root``."""
    root_s = _real(root)
    reads = [_real(p) for p in (readable if readable is not None else default_readable())]
    denies = [_real(p) for p in (denied if denied is not None else denied_roots())]
    executables = sorted({sys.executable, _real(sys.executable)})
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        # No other programs: `open <url>` would reach the network through LaunchServices,
        # and `security`/`osascript` reach the Keychain and other apps.
        "(deny process-exec*)",
        *(f"(allow process-exec* (literal {_quote(e)}))" for e in executables),
        "(deny lsopen)",
        "(deny appleevent-send)",
        # Keychain, LaunchServices and pasteboard services (reachable through ctypes).
        (
            "(deny mach-lookup"
            ' (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd")'
            ' (global-name-regex #"^com\\.apple\\.securityd") (global-name-regex #"^com\\.apple\\.security\\.")'
            ' (global-name "com.apple.coreservices.launchservicesd") (global-name-regex #"^com\\.apple\\.lsd\\.")'
            ' (global-name "com.apple.pasteboard.1") (global-name-regex #"^com\\.apple\\.pboard"))'
        ),
        "(deny file-write*)",
        f"(allow file-write* (subpath {_quote(root_s)}))",
        (
            '(allow file-write* (literal "/dev/null") (literal "/dev/zero") (literal "/dev/dtracehelper")'
            ' (regex #"^/dev/tty") (regex #"^/dev/fd/"))'
        ),
    ]
    lines += [f"(deny file-read* (subpath {_quote(d)}))" for d in denies]
    # Path lookups stat every parent directory, so allow metadata (not contents) of the parents.
    parents = sorted({str(parent) for p in [root_s, *reads] for parent in Path(p).parents})
    lines += [f"(allow file-read-metadata (literal {_quote(p)}))" for p in parents]
    lines += [f"(allow file-read* (subpath {_quote(p)}))" for p in [root_s, *reads]]
    # The import system lists each sys.path entry, e.g. the src/ dir holding the package.
    lines += [f"(allow file-read* (literal {_quote(str(Path(p).parent))}))" for p in reads]
    return "\n".join(lines) + "\n"


def wrap(command: list[str], profile_text: str) -> list[str]:
    return [SANDBOX_EXEC, "-p", profile_text, *command]


_AVAILABLE = False


def available() -> bool:
    """Whether ``sandbox-exec`` exists here and can apply a profile (only success is cached)."""
    global _AVAILABLE
    if _AVAILABLE:
        return True
    if sys.platform != "darwin" or not Path(SANDBOX_EXEC).exists():
        return False
    try:
        probe = subprocess.run(
            [SANDBOX_EXEC, "-p", "(version 1)(allow default)(deny network*)", "/usr/bin/true"],
            capture_output=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    _AVAILABLE = probe.returncode == 0
    return _AVAILABLE
