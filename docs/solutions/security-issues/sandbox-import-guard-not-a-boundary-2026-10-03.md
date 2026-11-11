---
title: "Import-guard sandbox does not isolate Python detectors from the answer key"
category: security-issues
date: 2026-10-03
problem_type: security_issue
component: tooling
root_cause: missing_permission
resolution_type: code_fix
severity: high
tags: [sandbox, detector-isolation, duckdb, stage-a, answer-key, seatbelt, sandbox-exec, macos]
last_updated: 2026-11-09
---

# Import-guard sandbox does not isolate Python detectors from the answer key

## Problem

Model-written detectors run in `redflag_sim.sandbox` (`python -I` subprocess, minimal env, import allowlist, timeout). The plan called this "not a security boundary". The review showed that for **Python** detectors this breaks a product requirement, not just hardening: a detector must never see examples or evidence.

## Symptoms

A probe `detector.py` run through `run_detector` could:

- open a **new** `duckdb.connect()`. `SET enable_external_access = false` only locks the connection handed to `detect(con)`. The new connection can then `read_csv` any absolute path.
- call builtin `open()` on any file the user can read, such as `runtime/stage_a/<card>/examples_ws_runs/*/.../answer/evidence.csv`, example scripts, or the repo's `.env`.
- import anything via `exec(compile("import os, subprocess", "/elsewhere.py", "exec"))`. The guard in `_bootstrap.py` only checks frames whose `co_filename` is under the work dir.

Whatever the detector raises comes back to the detector author: through `check_detector` during authoring, and through `Failure.detail` on the next attempt. So file contents, including the API key, can reach the model and its transcripts.

What did hold: the sandbox env really is minimal. `OPENAI_API_KEY` was not in `os.environ`.

## What didn't work

- Relying on `enable_external_access = false` alone. It is per-connection.
- Tightening the import guard. Any frame-based guard can be bypassed by `exec`/`compile` with a fake filename. You can't build a boundary inside the same interpreter.

## Solution

Stage A accepts **SQL detectors only** (`authors.DETECTOR_FILE = "detector.sql"`):

- SQL runs in the driver's single DuckDB connection with `enable_external_access = false` and `lock_configuration = true`, so the query cannot read files.
- `author_detector` deletes any stray `detector.py` before each attempt, because Deep Agents has no delete tool.
- A missing `detector.sql` counts as a failed attempt and is reported back to the author.
- The detector-author prompt says Python detectors are not accepted.

`run_detector` still supports `.py` for future use. The pipeline never runs a model-written one.

## Why this works

All SQL runs through the one connection whose external access is disabled and locked, and a SQL detector cannot open a second connection or run Python.

## Update 2026-11-09: the OS boundary exists (macOS Seatbelt)

`sandbox/seatbelt.py` generates a profile per run. `run_script` wraps the child as `sandbox-exec -p <profile> python -I boot.py`, with the import guard kept as a second layer (Plan 2026-11-09-001, Unit 6). Things learned while building it:

- **Seatbelt matches resolved paths.** A deny on `$(mktemp -d)` (`/var/folders/...`) silently did nothing, because the kernel sees `/private/var/folders/...`. Always `os.path.realpath` every path in the profile.
- **The last matching rule wins.** Write the profile as `(allow default)`, then denies (network, all writes, reads under `$HOME` and the temp dir), then specific allows (run root, venv, base Python, package). An allow placed *before* the broader deny was overridden.
- **Python needs more than the package subpath.** The import system lists each `sys.path` entry, so the package's parent (`src/` for an editable install) needs a `file-read*` literal. Path lookups also stat every parent directory, so parents get `file-read-metadata` only.
- **Nested `sandbox-exec` works.** It ran inside another `sandbox-exec`, so Codex-run tools (already under Codex's Seatbelt profile) can still wrap their own subprocesses.
- **Fail closed, in code.** `check_sandbox()` runs before the run root is even created. It raises `SandboxUnavailable` when `sandbox-exec` is missing or can't apply a trivial profile, or when `REDFLAG_SIM_SANDBOX=guard` is combined with `REDFLAG_SIM_UNTRUSTED=1` (set by the app worker).
- **The guard really isn't a boundary.** The probe test run once in `guard` mode left `~/redflag-sandbox-probe.txt` in the home directory; under Seatbelt the same write is `PermissionError`. Tests about the OS layer pin `REDFLAG_SIM_SANDBOX=seatbelt` themselves, so a developer's guard-mode shell can't silently weaken them, and they delete that file before asserting.

- **`allow default` still leaves side doors (found in review).** File and network denies alone let sandboxed code exec `/usr/bin/open <url>` (LaunchServices opens the URL in the unsandboxed browser: exfiltration without a socket), `/usr/bin/security` or `osascript`, and call Security.framework through ctypes. A Keychain item created by the same `python` binary is readable without a prompt. Deny `process-exec*` except the resolved interpreter, plus `lsopen`, `appleevent-send`, and mach lookups of `com.apple.SecurityServer`/`securityd`, `launchservicesd`/`lsd` and the pasteboard. Verify each one: `SecKeychainCopyDefault` returns 0 outside the sandbox and `-25307` inside.
- **Symlinks are writes.** Seatbelt allows writes under the run root, and creating a symlink is a write. An example script could link `out/world/observable/transactions.csv` to `~/.ssh/id_rsa`, and the *unsandboxed* parent would read or copy it. Remove and refuse symlinks after every run, and refuse symlinked inputs.
- **Test against real files, not directories.** The first "can't read the app data" probe opened a directory and failed with `IsADirectoryError` with or without the sandbox. Probe a real file at the real location, and assert `PermissionError`.

Verified by `tests/sandbox/test_os_sandbox.py`:

- no TCP connect and no DNS
- denied: another card's `detector.sql`, repo files, another run's `evidence.csv` in the temp dir, writes outside the run or under `$HOME`
- DuckDB detectors still run
- fails closed when `sandbox-exec` is missing

## Prevention

- Python or networkx detectors may come back now that the OS boundary exists, but only with a profile that also hides the run's *own* `answer/` directory. Today the example's evidence is exported inside the example's run root, and the detector runs in a separate root holding only `inputs/` copies, so keep it that way. On Linux, use bwrap/nsjail or a container behind the same `run_script`.
- Keep example runs and answer keys out of any path a sandboxed process can read once that exists.
- Treat everything that flows back to an author (tool output, failure details) as a leakage channel. Test it, e.g. `test_detector_sees_only_observable_tables` uses the absolute path of the real `evidence.csv`.
- Keep `.env` in the **repo** `.gitignore`. A global ignore rule doesn't protect other clones or CI.
