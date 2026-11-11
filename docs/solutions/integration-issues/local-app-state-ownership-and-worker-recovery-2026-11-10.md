---
title: "Local app: one owner for card state, PID-aware job recovery, single-instance lock, and session-scoped test env"
category: integration-issues
date: 2026-11-10
problem_type: integration_issue
component: background_job
root_cause: logic_error
resolution_type: code_fix
severity: high
tags: [local-app, streamlit, sqlite, worker, crash-recovery, state-machine, stage-a, pytest-fixtures, launcher, stale-modules, logging]
last_updated: 2026-11-10
---

# Local app: one owner for card state, PID-aware job recovery, single-instance lock, and session-scoped test env

## Problem

The local app (Plan 2026-11-09-001, Units 8–10) runs Stage A in a worker process and keeps workflow state in SQLite, while the card's files stay on disk. Each of the following looked fine in the happy-path tests and broke under a crash or an unusual launch. The review found them.

## 1. Two writers of a card's status made a crash unrecoverable

**Symptom.** `run_stage_a` installed the examples and detector and wrote `status: behavior_review` into `card.yaml` *before* the app committed its database. A crash in between left the YAML saying `behavior_review` while the DB said `meaning_approved`. Every rerun then raised `StageAError`, because the pipeline gates on the YAML status and `behavior_review` is not runnable, so the card was stuck. The crash message also claimed "Nothing was changed".

**Fix.** Give the state one owner. `run_stage_a(..., app_managed=True)` skips the YAML status gate and never writes `status:`. The app commits its DB and then mirrors the state into YAML (`set_status`). Everything that can still fail (scenario selection, edge questions, rendering the review) runs *before* `_install` touches the card directory. The crash message now says to rerun instead of claiming nothing changed.

## 2. Recovery must look at the worker's PID, not only the row state

`recover()` marked every `running` job failed at launch. If an old worker was still alive (for example after the launcher was SIGKILLed), its job was "failed", the user could start a second Stage A on the same card, and the old worker's late `finish()` flipped `failed` back to `done`.

**Fix.**
- `recover()` fails only rows whose `pid` is dead (`os.kill(pid, 0)`).
- `finish()` updates `WHERE id = ? AND state = 'running'`.
- The worker loop survives DB errors (with backoff).
- On SIGTERM the worker marks its job failed and kills the sandboxed process group: `run_script` kills the group on *any* `BaseException`, not only on timeout.
- The launcher polls the worker and restarts it if it exits.
- UI pages never call `recover()`. A cached Streamlit service that recovers on first use can fail a job the worker has just claimed.

## 3. "Is it already running?" needs a lock, not a state file

Single-instance detection read `<home>/app.json`, which is written only after Streamlit is healthy. Two quick launches both saw "not running" and both started a worker. The launcher now holds `fcntl.flock(<home>/app.lock, LOCK_EX | LOCK_NB)` for its whole lifetime. A second launch that cannot take the lock waits for `app.json` and opens that URL. `flock` locks belong to the open file description, so a second launch in the same process (as in the tests) is refused correctly too.

## 4. Closing the Terminal window is SIGHUP

`redflag-sim app` runs in Terminal. Closing the window sends SIGHUP, whose default action kills the launcher without running `finally:`. Streamlit and the worker are started with `start_new_session=True`, so they were orphaned. Install SIGHUP and SIGTERM handlers that raise `SystemExit` in the launcher (and the worker). This was verified by sending SIGHUP to a real launcher: both children exited.

## 5. Session-scoped fixtures run before function-scoped env pins

A function-scoped autouse fixture deleted `REDFLAG_SIM_SANDBOX`, but the session-scoped `reviewed_home` fixture, which runs a Stage A job, was set up *first*. With `REDFLAG_SIM_SANDBOX=guard` exported in the developer's shell, the job ran in guard mode. The worker refuses guard mode for untrusted input, so 39 app tests errored. A session fixture must pin its own env (`with pytest.MonkeyPatch.context() as mp:`) and skip when Seatbelt is unavailable.

## 6. The launch token must survive navigation

`st.switch_page` dropped `?token=` from the address bar, so a browser reload on any page after Home showed "open the app from the launcher". Write the token back into `st.query_params` on every run of a trusted session. It rotates on every launch.

## 7. A code update while the app runs mixes new pages with old modules

**Symptom.** In live use, "This app has encountered an error" appeared twice. It could not be reproduced on a fresh copy of the user's data. The traceback was only in the Terminal, because the pages hide error details. After `<home>/logs/app.log` was added, it showed:

```
pages/check.py: from redflag_sim.cards import rule_warnings
ImportError: cannot import name 'rule_warnings' from 'redflag_sim.cards'
```

**Root cause.** Streamlit compiles each page file when that page is first visited, but keeps already-imported modules for the life of the process (and `fileWatcherType = "none"` reloads nothing). A page first opened after an update runs new code against old modules. The first error was most likely the same thing: the new Triage page calling `service.item_job`, which the old in-memory `Service` lacked.

**Fix.**
- The launcher passes a code stamp (number of package `.py` files plus the newest mtime) to Streamlit. On every run, `Home.py` compares it with the files on disk *before* importing anything else. When they differ, it shows "The app was updated while it was running. Restart it…" instead of crashing. Keep `app/stamp.py` tiny and stable, because it is itself held in memory.
- Copy all process output to `<home>/logs/app.log`, so a hidden page error can be read without asking the user. Streamlit logs "Uncaught app execution" plus the traceback even with `showErrorDetails = "none"`.

**Lesson.** "Can't reproduce on a fresh copy" for a long-running local app often means a version skew between the code on disk and the code in memory. Ask when the app was started relative to the last change.

## Prevention

- Before a long job, write down which component owns each piece of state (DB row, YAML status, files). Exactly one component writes each one, and it writes it last.
- Test crash paths with real processes: kill the worker mid-job, send SIGHUP to the launcher, run two launches. Unit tests on the queue alone missed all of these.
- Run the suite once with the "unusual" env a developer might export (`REDFLAG_SIM_SANDBOX=guard`). It found the fixture-scope bug at once.
- Related: [sandbox-import-guard-not-a-boundary-2026-10-03.md](../security-issues/sandbox-import-guard-not-a-boundary-2026-10-03.md) (why jobs set `REDFLAG_SIM_UNTRUSTED=1`).
