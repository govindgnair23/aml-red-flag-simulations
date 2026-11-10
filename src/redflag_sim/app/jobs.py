"""Jobs: a queue in SQLite and a separate worker process that runs one job at a time.

Pages submit jobs through the service and poll their progress. The worker claims the
oldest queued job, runs it, and records the outcome and token usage. If the app (and
so the worker) dies mid-job, ``recover`` marks the job failed at the next start. Card
directories are left as they were, because Stage A changes a card only at the very
end of a run.

Kinds: ``intake`` (text or PDF → triaged draft cards), ``intake_one`` (re-author one
item after a triage override), ``stage_a`` and ``diagnostic_sleep`` (used to test crash
recovery).
"""

from __future__ import annotations

import json
import os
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

KINDS = ("intake", "intake_one", "stage_a", "diagnostic_sleep")
ACTIVE = ("queued", "running")
CRASH_MESSAGE = "The app stopped while this job was running. Nothing was changed; you can start it again."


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
    usage = usage or {}
    store.run(
        "UPDATE jobs SET state = ?, error = ?, finished = ?, input_tokens = ?, output_tokens = ?, model = ? "
        "WHERE id = ?",
        "failed" if error else "done", error, now(), usage.get("input_tokens"), usage.get("output_tokens"),
        model, job_id,
    )


def recover(store: Store) -> int:
    """Mark jobs left running by a dead worker as failed (call at app start)."""
    with store.connect() as con:
        return con.execute(
            "UPDATE jobs SET state = 'failed', error = ?, finished = ? WHERE state = 'running'",
            (CRASH_MESSAGE, now()),
        ).rowcount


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
            }[job["kind"]]
            usage, model = handler(job)
        finish(store, job["id"], usage=usage, model=model)
    except Exception as exc:  # noqa: BLE001 -- recorded on the job for the user, never re-raised
        finish(store, job["id"], error=f"{type(exc).__name__}: {exc}")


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

    service = Service(AppPaths(home))
    while True:
        if parent is not None and os.getppid() != parent:
            return
        job = claim_next(service.store, os.getpid())
        if job is None:
            time.sleep(poll)
            continue
        execute(service, job)


def start_worker(home: Path, env: dict[str, str]) -> subprocess.Popen:
    """Start the worker as a child process with ``env`` (model keys) added to its environment."""
    return subprocess.Popen(
        [sys.executable, "-m", "redflag_sim.app.worker", "--home", str(home), "--parent", str(os.getpid())],
        env={**os.environ, **env, UNTRUSTED_ENV: "1"},
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
