"""Jobs: a queue in SQLite and a separate worker process that runs one job at a time.

Pages submit jobs through the service and poll their progress. The worker claims the
oldest queued job, runs it, and records the outcome and token usage. If the app (and
so the worker) dies mid-job, ``recover`` marks the job failed at the next start. Card
directories are left as they were, because Stage A changes a card only at the very
end of a run.

Kinds: ``intake`` (text or PDF → triaged draft cards), ``intake_one`` (re-author one
item after a triage override), ``stage_a``, ``reroute`` (route a changed meaning again),
``stage_b`` (one Stage B run, or the resumption of one: finished episodes are kept in the
run directory, so a failed job's run can be resumed), ``segment_check`` (every approved
detector against approved segment templates, R96), ``segment_suggest`` (segments suggested for
the institution, R84), ``segment_draft`` (a new draft version of a segment template from the
segment author: a new segment, a widening (R92a) or a redraft from answers, R86),
``segment_questions`` ("ask me more", R86) and ``diagnostic_sleep`` (used to test
crash recovery).
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from redflag_sim.app.store import AppPaths, Store, now
from redflag_sim.sandbox.runner import UNTRUSTED_ENV

if TYPE_CHECKING:
    from redflag_sim.app.service import Service

KINDS = ("intake", "intake_one", "stage_a", "reroute", "stage_b", "segment_check", "segment_suggest",
         "segment_draft", "segment_questions", "diagnostic_sleep")
ACTIVE = ("queued", "running")
CRASH_MESSAGE = "The app stopped while this job was running. Start it again to get a complete result."
CLOSED_MESSAGE = "The app was closed while this job was running. Start it again to get a complete result."


def submit(store: Store, kind: str, *, card_id: str | None = None, payload: dict[str, Any] | None = None) -> int:
    if kind not in KINDS:
        raise ValueError(f"unknown job kind {kind!r}")
    return store.run(
        "INSERT INTO jobs(kind, card_id, payload, state, created) VALUES (?, ?, ?, 'queued', ?)",
        kind, card_id, json.dumps(payload or {}), now(),
    )


def claim_next(store: Store, pid: int) -> dict[str, Any] | None:
    with store.connect() as con:
        row = con.execute("SELECT id FROM jobs WHERE state = 'queued' ORDER BY id LIMIT 1").fetchone()
        if row is None:
            return None
        changed = con.execute(
            "UPDATE jobs SET state = 'running', pid = ?, started = ? WHERE id = ? AND state = 'queued'",
            (pid, now(), row["id"]),
        ).rowcount
    return get(store, row["id"]) if changed else None


def get(store: Store, job_id: int) -> dict[str, Any] | None:
    job = store.one("SELECT * FROM jobs WHERE id = ?", job_id)
    if job is not None:
        job["payload"] = json.loads(job["payload"])
    return job


def progress(store: Store, job_id: int, text: str) -> None:
    store.run("UPDATE jobs SET progress = ? WHERE id = ?", text, job_id)


def finish(store: Store, job_id: int, *, error: str = "", usage: dict[str, int] | None = None,
           model: str | None = None) -> None:
    """Record a job's outcome, unless it is no longer running (e.g. recovery already failed it)."""
    usage = usage or {}
    store.run(
        "UPDATE jobs SET state = ?, error = ?, finished = ?, input_tokens = ?, output_tokens = ?, model = ? "
        "WHERE id = ? AND state = 'running'",
        "failed" if error else "done", error, now(), usage.get("input_tokens"), usage.get("output_tokens"),
        model, job_id,
    )


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def recover(store: Store) -> int:
    """Mark jobs whose worker process is gone as failed (call at app start, before the worker)."""
    dead = [r["id"] for r in store.all("SELECT id, pid FROM jobs WHERE state = 'running'") if not _alive(r["pid"])]
    with store.connect() as con:
        for job_id in dead:
            con.execute("UPDATE jobs SET state = 'failed', error = ?, finished = ? WHERE id = ? AND state = 'running'",
                        (CRASH_MESSAGE, now(), job_id))
    return len(dead)


def active_for(store: Store, card_id: str) -> dict[str, Any] | None:
    return store.one(
        "SELECT * FROM jobs WHERE card_id = ? AND state IN ('queued', 'running') ORDER BY id LIMIT 1", card_id
    )


@contextmanager
def untrusted_input():
    """Model-written code run by jobs handles user-supplied input: require the OS sandbox."""
    old = os.environ.get(UNTRUSTED_ENV)
    os.environ[UNTRUSTED_ENV] = "1"
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(UNTRUSTED_ENV, None)
        else:
            os.environ[UNTRUSTED_ENV] = old


@contextmanager
def institution_snapshot(service: Service, job: dict[str, Any]):
    """Build the whole job under one copy of the saved profile (R71, advisor 9).

    The profile is loaded once (a corrupt file fails the job), written next to the job's runs
    and named in ``REDFLAG_SIM_INSTITUTION`` for the job's duration, so a save made meanwhile
    can't mix two profiles in one check.
    """
    from redflag_sim.institution_runtime import INSTITUTION_ENV
    from redflag_sim.world.institution import save_profile

    profile = service.institution()
    snapshot = service.paths.runs / f"job{job['id']}_institution.yaml"
    save_profile(profile, snapshot)
    old = os.environ.get(INSTITUTION_ENV)
    os.environ[INSTITUTION_ENV] = str(snapshot)
    try:
        yield profile
    finally:
        if old is None:
            os.environ.pop(INSTITUTION_ENV, None)
        else:
            os.environ[INSTITUTION_ENV] = old


def execute(service: Service, job: dict[str, Any]) -> None:
    """Run one claimed job and record its outcome (never raises)."""
    store = service.store
    try:
        with untrusted_input():
            if job["kind"] == "diagnostic_sleep":
                time.sleep(float(job["payload"].get("seconds", 1)))
                finish(store, job["id"])
                return
            handler = {
                "intake": service.run_intake_job,
                "intake_one": service.run_intake_one_job,
                "stage_a": service.run_stage_a_job,
                "reroute": service.run_reroute_job,
                "stage_b": service.run_stage_b_job,
                "segment_check": service.run_segment_check_job,
                "segment_suggest": service.run_segment_suggest_job,
                "segment_draft": service.run_segment_draft_job,
                "segment_questions": service.run_segment_questions_job,
            }[job["kind"]]
            with institution_snapshot(service, job):
                usage, model = handler(job)
        finish(store, job["id"], usage=usage, model=model)
    except Exception as exc:  # noqa: BLE001 -- recorded on the job for the user, never re-raised
        finish(store, job["id"], error=f"{type(exc).__name__}: {exc}")
    except BaseException:  # the worker is being stopped (SystemExit / KeyboardInterrupt)
        finish(store, job["id"], error=CLOSED_MESSAGE)
        raise


def run_pending(service: Service) -> int:
    """Run every queued job in this process (tests and inline mode). Returns how many ran."""
    count = 0
    while (job := claim_next(service.store, os.getpid())) is not None:
        execute(service, job)
        count += 1
    return count


def worker_main(home: Path, *, poll: float = 1.0, parent: int | None = None) -> None:
    """The worker process: claim and run jobs until the parent app exits."""
    from redflag_sim.app.service import Service

    def _stop(signum, frame):  # the launcher stops the worker with SIGTERM
        raise SystemExit(0)

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _stop)
    service = Service(AppPaths(home))
    backoff = poll
    while True:
        if parent is not None and os.getppid() != parent:
            return
        try:
            job = claim_next(service.store, os.getpid())
            if job is None:
                time.sleep(poll)
                continue
            execute(service, job)
            backoff = poll
        except Exception as exc:  # noqa: BLE001 -- e.g. the database is locked: keep the worker alive
            print(f"worker: {type(exc).__name__}: {exc}", file=sys.stderr)
            time.sleep(backoff)
            backoff = min(backoff * 2, 30.0)


def start_worker(home: Path, env: dict[str, str], *, capture: bool = False) -> subprocess.Popen:
    """Start the worker as a child process with ``env`` (model keys) added to its environment.

    ``capture`` pipes its output (stdout and stderr together) for the launcher's log.
    """
    return subprocess.Popen(
        [sys.executable, "-m", "redflag_sim.app.worker", "--home", str(home), "--parent", str(os.getpid())],
        env={**os.environ, **env, UNTRUSTED_ENV: "1"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        start_new_session=True,
    )
