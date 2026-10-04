---
title: "Import-guard sandbox does not isolate Python detectors from the answer key"
category: security-issues
date: 2026-10-03
problem_type: security_issue
component: tooling
root_cause: missing_permission
resolution_type: code_fix
severity: high
tags: [sandbox, detector-isolation, duckdb, stage-a, answer-key]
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

## Prevention

- Before re-enabling Python or networkx detectors (or running untrusted cards), put the sandbox behind an **OS boundary**: `sandbox-exec` on macOS, or bwrap/nsjail/a container on Linux. Allow file reads only from the venv and the work dir, and deny network access.
- Keep example runs and answer keys out of any path a sandboxed process can read once that exists.
- Treat everything that flows back to an author (tool output, failure details) as a leakage channel. Test it, e.g. `test_detector_sees_only_observable_tables` uses the absolute path of the real `evidence.csv`.
- Keep `.env` in the **repo** `.gitignore`. A global ignore rule doesn't protect other clones or CI.
