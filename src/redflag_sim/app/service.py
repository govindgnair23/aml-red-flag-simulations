"""The UI-independent operations of the local app (R27, R30, R34, R35).

Streamlit pages call these in-process. There is no HTTP API in v1. Every state
change goes through the state machine (``state``), and every human decision through a
``Session`` that ``open_session`` issued after the launch-token and Host/Origin
checks. Approval exists only as ``approve(session, card_id)``.

Model work (intake, Stage A, Stage B runs) runs as jobs in the worker process (``jobs``).
The ``run_*_job`` methods are what the worker executes.
"""

from __future__ import annotations

import getpass
import json
import secrets
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from redflag_sim.app import downloads, jobs, keys, security
from redflag_sim.app.errors import AppError, NotAllowed, Session
from redflag_sim.app.estimate import Estimate, estimate
from redflag_sim.app.evidence_pack import build_pack, sha256_file
from redflag_sim.app.segments_service import (
    NeedsWidening,
    Preview,
    SegmentsMixin,
    WideningOffer,
)
from redflag_sim.app.state import RUNNABLE, InvalidTransition, transition
from redflag_sim.app.store import AppPaths, Store, now
from redflag_sim.cards import (
    Card,
    CardError,
    dump_card,
    load_card,
    set_param,
    set_scope,
    set_status,
    unanswered,
)
from redflag_sim.institution_cards import range_conflicts, unrunnable, variant_forbidden
from redflag_sim.institution_runtime import active_profile
from redflag_sim.stage_a import questions as q
from redflag_sim.stage_a.backends import (
    AuthorBackend,
    make_backend,
    model_spec,
    router_model_spec,
)
from redflag_sim.stage_a.questions import EdgeQuestion
from redflag_sim.stage_a.scenarios import Scenario
from redflag_sim.world.institution import (
    Profile,
    ProfileError,
    load_profile,
    save_profile,
)

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
#: Internal triage routing backends; the first is the default. Never shown in the app.
ROUTING_BACKENDS = ("model", "jev")
#: The most episodes one run may plan (v1).
MAX_EPISODES = 25
#: A run's status: ``queued``/``running`` while its job is, then ``complete``, ``short``, ``failed`` or ``stopped``.
RUN_ACTIVE = ("queued", "running")
RESUMABLE = ("failed", "stopped")
#: Episodes get this much ordinary history before their red flag, inside the test period
#: (``RunSpec.history_months``), and the red flags need room after it.
HISTORY_MONTHS = 6
MIN_PERIOD_MONTHS = HISTORY_MONTHS + 1
#: Exceptions from these packages are the model provider being unreachable or refusing a
#: call: the run stops and can be resumed, like a ``BackendError``.
MODEL_PROVIDER_PACKAGES = ("openai", "anthropic", "httpx", "httpcore", "google", "ollama", "groq", "mistralai")


def default_period(today: date) -> tuple[date, date]:
    """The twelve full months before ``today``: six of history, then six for the red flags."""
    end = today.replace(day=1) - timedelta(days=1)
    return _month_start(end, 11), end


def _month_start(end: date, months_back: int) -> date:
    month = end.month - months_back
    year = end.year + (month - 1) // 12
    return date(year, (month - 1) % 12 + 1, 1)


def _is_model_provider_error(exc: BaseException) -> bool:
    if isinstance(exc, ConnectionError | TimeoutError):
        return True
    return any(cls.__module__.split(".")[0] in MODEL_PROVIDER_PACKAGES for cls in type(exc).__mro__)
FINISHED = ("complete", "short")
STOPPED_MESSAGE = "The app stopped during this run. Finished episodes are kept; resume to finish the rest."


#: What the app says before an answer changes the card (R65).
CHANGE_WARNING = "This answer changes what the red flag means, so the check will run again."


class ChangeNeedsConfirmation(AppError):
    """The answer would change the card; the user must confirm after seeing ``CHANGE_WARNING``."""

    def __init__(self) -> None:
        super().__init__(CHANGE_WARNING)


@dataclass(frozen=True)
class ApprovedCard:
    card_id: str
    version: int
    card_dir: Path
    detector: Path
    detector_sha256: str


AuthorFactory = Callable[[], AuthorBackend]


def _number_or_text(raw: str) -> Any:
    try:
        number = float(raw)
    except ValueError:
        return raw
    return int(number) if number.is_integer() else number


def _params_snapshot(card: Card) -> dict[str, Any]:
    """What the examples were written for: parameter values, precision and margins, and confirmed scopes.

    Precision and margin are included because the example author writes near-misses outside
    an approximate threshold's margin: a firm → approximate change needs new examples.
    """
    out: dict[str, Any] = {}
    for ref in card.param_refs():
        p = card.param(ref)
        out[ref] = p.value
        if p.precision is not None:
            out[f"precision:{ref}"] = [p.precision, p.effective_margin]
    for c in card.conditions:
        if c.scope is not None:
            out[f"scope:{c.id}"] = c.scope.to_dict()
    return out


__all__ = ["AppError", "NeedsWidening", "NotAllowed", "Preview", "Service", "Session", "WideningOffer"]


class Service(SegmentsMixin):
    def __init__(
        self,
        paths: AppPaths | None = None,
        *,
        token: str | None = None,
        port: int | None = None,
        author_factory: AuthorFactory | None = None,
        stage_b_overrides: Mapping[str, Any] | None = None,
    ) -> None:
        """``stage_b_overrides``: extra ``run_stage_b`` arguments (``planner``, ``generate``,
        ``background``) for offline tests; the app never sets them."""
        self.paths = paths or AppPaths.default()
        self.paths.ensure()
        self.store = Store(self.paths.db)
        self._token = token if token is not None else security.expected_token()
        self._port = port if port is not None else security.expected_port()
        self._sessions: set[str] = set()
        self._author_factory = author_factory
        self._stage_b_overrides: dict[str, Any] = dict(stage_b_overrides or {})
        self.ensure_builtin_segments()

    # ------------------------------------------------------------------ sessions
    def open_session(self, token: str | None, headers: Mapping[str, str]) -> Session:
        """Trust a browser session: its token must match this launch, its headers this machine."""
        if not security.tokens_match(self._token, token):
            raise NotAllowed("Please open the app from the launcher (`uv run redflag-sim app`).")
        ok, reason = security.headers_ok(headers, self._port)
        if not ok:
            raise NotAllowed(f"This request did not come from the app on this computer ({reason}).")
        session = Session(secrets.token_hex(16))
        self._sessions.add(session.id)
        return session

    def _require(self, session: Session | None) -> None:
        if session is None or session.id not in self._sessions:
            raise NotAllowed("This action needs the app opened from the launcher.")

    # ------------------------------------------------------------------ authors
    def _author(self) -> AuthorBackend:
        if self._author_factory is not None:
            return self._author_factory()
        return make_backend(self.store.setting("backend"), spec=self.model())

    def _router_author(self, author: AuthorBackend) -> AuthorBackend:
        """Routing runs on the router model; with an injected author factory (tests) on that author."""
        if self._author_factory is not None:
            return author
        return make_backend(self.store.setting("backend"), spec=router_model_spec())

    def _router(self, author: AuthorBackend):
        """The triage router. ``routing_backend`` is ``model`` (default) or ``jev``; the latter is used only
        after a recorded evaluation win, and always falls back to the model router (R50)."""
        from redflag_sim.intake.routing import FallbackRouter, ModelRouter

        model_router = ModelRouter(self._router_author(author))
        if (self.store.setting("routing_backend") or ROUTING_BACKENDS[0]) != "jev":
            return model_router
        from redflag_sim.intake.jev import JevRouter, ModelReasoner

        return FallbackRouter(JevRouter.from_env(reasoner=ModelReasoner(model_router.backend)), model_router)

    @staticmethod
    def _usage(author: AuthorBackend) -> dict[str, int] | None:
        usage = getattr(author, "usage", None)
        return dict(usage) if usage else None

    # ------------------------------------------------------------------ cards
    def _row(self, card_id: str) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM cards WHERE id = ?", card_id)
        if row is None:
            raise AppError(f"There is no red flag {card_id!r}.")
        return row

    def card(self, card_id: str) -> Card:
        return load_card(self.paths.card_dir(card_id))

    def cards(self) -> list[dict[str, Any]]:
        rows = self.store.all("SELECT * FROM cards WHERE state != 'excluded' ORDER BY created, id")
        for row in rows:
            row["job"] = jobs.active_for(self.store, row["id"])
        return rows

    def card_state(self, card_id: str) -> str:
        return self._row(card_id)["state"]

    def _set_state(self, card_id: str, event: str, *, extra: dict[str, Any] | None = None) -> str:
        row = self._row(card_id)
        try:
            new = transition(row["state"], event)
        except InvalidTransition as exc:
            raise NotAllowed(str(exc)) from None
        card_dir = self.paths.card_dir(card_id)
        version = load_card(card_dir).version
        fields = {"state": new, "version": version, "updated": now(), **(extra or {})}
        sets = ", ".join(f"{k} = ?" for k in fields)
        self.store.run(f"UPDATE cards SET {sets} WHERE id = ?", *fields.values(), card_id)
        if new != "excluded":
            set_status(card_dir, new)
        if row["state"] == "approved" and new != "approved":
            self.queue_segment_checks()  # the approved set changed: check what is left (R96)
        return new

    def _insert_card_row(self, card: Card, *, triage: str, reason: str, tags: str | None = None) -> None:
        stamp = now()
        self.store.run(
            "INSERT INTO cards(id, state, version, triage, reason, tags, created, updated)"
            " VALUES (?, 'draft', ?, ?, ?, ?, ?, ?)",
            card.id, card.version, triage, reason, tags, stamp, stamp,
        )

    def _add_card(self, card: Card, *, triage: str, reason: str, tags: str | None = None) -> None:
        """``tags``: the internal taxonomy routing as JSON (R40, R50), kept for type-specific playbooks."""
        card_dir = self.paths.card_dir(card.id)
        card_dir.mkdir(parents=True, exist_ok=True)
        dump_card(card.with_status("draft"), card_dir)
        self._insert_card_row(card, triage=triage, reason=reason, tags=tags)
        record = {"triage": triage, "reason": reason}
        if tags:
            record["tags"] = json.loads(tags)
        self._audit(card.id, "drafted", card.version, record)

    def card_tags(self, card_id: str) -> dict[str, Any] | None:
        """The internal taxonomy routing for a card (never shown in the UI), or None."""
        row = self.store.one("SELECT tags FROM cards WHERE id = ?", card_id)
        return json.loads(row["tags"]) if row and row["tags"] else None

    def import_card(self, session: Session, source_dir: Path) -> str:
        """Bring an existing card directory (e.g. the prototype cards) into the workspace as a draft."""
        self._require(session)
        card = load_card(source_dir)
        if self.store.one("SELECT id FROM cards WHERE id = ?", card.id):
            raise AppError(f"{card.id} is already in the app.")
        target = self.paths.card_dir(card.id)
        shutil.copytree(source_dir, target)
        (target / "review.md").unlink(missing_ok=True)
        if card.status != "draft":
            set_status(target, "draft")  # keep the hand-written file as it is apart from status
        self._insert_card_row(card, triage="transactions", reason="Imported card.")
        self._audit(card.id, "imported", card.version, {"from": source_dir.name})
        return card.id

    def _refuse_while_running(self, card_id: str) -> None:
        if jobs.active_for(self.store, card_id):
            raise NotAllowed("A check is running for this red flag. Wait for it to finish.")

    def edit_param(self, session: Session, card_id: str, ref: str, value: Any = None, *,
                   semantics: str | None = None, comparison: str | None = None,
                   tolerance: float | None = None, precision: str | None = None,
                   margin: float | None = None) -> Card:
        """Change one parameter; past draft, the card returns to meaning approved (version + 1).

        ``precision`` is "firm" or "approximate" (with ``margin``, R63).
        """
        self._require(session)
        self._refuse_while_running(card_id)
        if self.card_state(card_id) == "excluded":
            raise NotAllowed("This red flag was excluded.")
        card = self.card(card_id)
        try:
            edited = set_param(card, ref, value, semantics=semantics, comparison=comparison, tolerance=tolerance,
                               precision=precision, margin=margin)
        except CardError as exc:
            raise AppError(str(exc)) from None
        if edited is card:
            return card
        self._save_edit(card_id, edited, {"ref": ref, "value": value, "semantics": semantics,
                                          "comparison": comparison, "tolerance": tolerance,
                                          "precision": precision, "margin": margin})
        return edited

    def set_scope(self, session: Session, card_id: str, condition_id: str, *,
                  codes: list[str] | None = None, same_as: str | None = None) -> Card:
        """Confirm which transactions a condition counts (R62); like any edit, version + 1 past draft."""
        self._require(session)
        self._refuse_while_running(card_id)
        if self.card_state(card_id) == "excluded":
            raise NotAllowed("This red flag was excluded.")
        card = self.card(card_id)
        try:
            edited = set_scope(card, condition_id, codes=codes, same_as=same_as)
        except CardError as exc:
            raise AppError(str(exc)) from None
        if edited is card:
            return card
        self._save_edit(card_id, edited, {"scope": condition_id, "codes": codes, "same_as": same_as})
        return edited

    def unanswered(self, card_id: str) -> list[str]:
        """What Meaning still has to ask (a scope, firm or approximate, and playbook questions a
        re-route left open), in plain words."""
        return [text for _, text in unanswered(self.card(card_id))] + self._open_playbook_questions(card_id)

    def _open_playbook_questions(self, card_id: str) -> list[str]:
        """The text of each playbook question the last re-route left unanswered (its key if the
        playbook no longer has it)."""
        keys_open = self.unanswered_questions(card_id)
        if not keys_open:
            return []
        from redflag_sim.intake.author import routing_tags
        from redflag_sim.intake.routing import Routing
        from redflag_sim.playbooks import PlaybookError, compose

        try:
            routing = Routing.from_dict(self.card_tags(card_id) or {})
            texts = {x.key: x.text for x in compose(routing_tags(routing)).questions}
        except (KeyError, TypeError, ValueError, PlaybookError):
            texts = {}
        return [texts.get(k, k) for k in keys_open]

    def _refuse_unanswered(self, card_id: str, doing: str) -> None:
        missing = self.unanswered(card_id)
        if missing:
            raise NotAllowed(f"Answer the open questions on Meaning before {doing}: " + " ".join(missing))

    def _save_edit(self, card_id: str, edited: Card, record: dict[str, Any]) -> None:
        card_dir = self.paths.card_dir(card_id)
        dump_card(edited, card_dir)
        self._set_state(card_id, "edit")
        self._audit(card_id, "edited", edited.version, record)

    def confirm_meaning(self, session: Session, card_id: str) -> None:
        self._require(session)
        self._refuse_while_running(card_id)
        self._refuse_unanswered(card_id, "confirming")
        self._set_state(card_id, "confirm_meaning")
        self._audit(card_id, "meaning_confirmed", self.card(card_id).version, {})

    def delete_card(self, session: Session, card_id: str) -> None:
        """Drop a red flag and everything recorded for it, so it can be added again from scratch.

        Removes the card's files, Stage A results, answers, audit rows, jobs, run directories
        and its Triage entry. One "deleted" audit row (who, when, version, previous state) is
        kept so the trail shows the card existed and was removed.
        """
        self._require(session)
        self._refuse_while_running(card_id)
        row = self._row(card_id)
        card_dir = self.paths.card_dir(card_id)
        try:
            version = load_card(card_dir).version
        except (CardError, OSError):
            version = row["version"]
        with self.store.connect() as con:
            for table in ("stage_a", "answers", "audit", "jobs"):
                con.execute(f"DELETE FROM {table} WHERE card_id = ?", (card_id,))  # table names are constants
            con.execute("DELETE FROM intake_items WHERE card_id = ?", (card_id,))
            con.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        shutil.rmtree(card_dir, ignore_errors=True)
        for run in self.paths.runs.glob(f"{card_id}_v*"):
            shutil.rmtree(run, ignore_errors=True)
        self._audit(card_id, "deleted", version, {"previous_state": row["state"], "by": getpass.getuser(),
                                                 "was_approved": row["approved_version"] is not None})
        if row["state"] == "approved":
            self.queue_segment_checks()  # the approved set changed: check what is left (R96)

    def delete_intake_item(self, session: Session, item_id: int) -> None:
        """Remove a Triage entry (and its draft card, if it has one)."""
        self._require(session)
        item = self.store.one("SELECT * FROM intake_items WHERE id = ?", item_id)
        if item is None:
            raise AppError("Unknown item.")
        active = self.item_job(item_id)
        if active is not None and active["state"] in jobs.ACTIVE:
            raise NotAllowed("A card is being drafted for this red flag. Wait for it to finish.")
        if item["card_id"] and self.store.one("SELECT id FROM cards WHERE id = ?", item["card_id"]):
            self.delete_card(session, item["card_id"])
        self.store.run("DELETE FROM intake_items WHERE id = ?", item_id)

    def exclude(self, session: Session, card_id: str) -> None:
        self._require(session)
        self._refuse_while_running(card_id)
        self._set_state(card_id, "exclude")
        self._audit(card_id, "excluded", self.card(card_id).version, {})

    # ------------------------------------------------------------------ intake
    def submit_text(self, session: Session, text: str, *, document: str = "Pasted text") -> int:
        self._require(session)
        if not text or not text.strip():
            raise AppError("Paste some text first.")
        if len(text) > MAX_TEXT_CHARS:
            raise AppError(f"That is too long; paste at most {MAX_TEXT_CHARS:,} characters at a time.")
        sid = self.store.run("INSERT INTO submissions(document, kind, created) VALUES (?, 'text', ?)",
                             document, now())
        return jobs.submit(self.store, "intake", payload={"submission": sid, "text": text, "document": document})

    def submit_pdf(self, session: Session, filename: str, data: bytes) -> int:
        self._require(session)
        if not data.startswith(b"%PDF"):
            raise AppError("That file is not a PDF.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise AppError("That file is too large (the limit is 25 MB).")
        name = Path(filename).name or "upload.pdf"
        sid = self.store.run("INSERT INTO submissions(document, kind, created) VALUES (?, 'pdf', ?)", name, now())
        path = self.paths.uploads / f"submission_{sid}.pdf"
        path.write_bytes(data)
        return jobs.submit(self.store, "intake", payload={"submission": sid, "pdf": str(path), "document": name})

    def intake_items(self, submission: int | None = None) -> list[dict[str, Any]]:
        if submission is None:
            return self.store.all("SELECT * FROM intake_items ORDER BY id")
        return self.store.all("SELECT * FROM intake_items WHERE submission_id = ? ORDER BY id", submission)

    def item_job(self, item_id: int) -> dict[str, Any] | None:
        """The latest re-drafting job for an intake item (after a triage override), if any."""
        for job in self.store.all("SELECT * FROM jobs WHERE kind = 'intake_one' ORDER BY id DESC"):
            if json.loads(job["payload"]).get("item") == item_id:
                return job
        return None

    def submissions(self) -> list[dict[str, Any]]:
        return self.store.all("SELECT * FROM submissions ORDER BY id DESC")

    def _taken_ids(self) -> set[str]:
        return {r["id"] for r in self.store.all("SELECT id FROM cards")} | {
            p.name for p in self.paths.cards.iterdir() if p.is_dir()
        }

    def _store_item(self, submission: int, item) -> None:
        tags = json.dumps(item.routing.to_dict()) if getattr(item, "routing", None) is not None else None
        self.store.run(
            "INSERT INTO intake_items(submission_id, statement, citation, triage, reason, status, card_id, tags,"
            " created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            submission, item.statement.text, item.statement.citation, item.triage, item.reason, item.status,
            item.card.id if item.card else None, tags, now(),
        )
        if item.card is not None:
            self._add_card(item.card, triage=item.triage, reason=item.reason, tags=tags)

    def run_intake_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        from redflag_sim.intake import author_card, pdf_pages, split_statements
        from redflag_sim.intake.extract import document_text
        payload = job["payload"]
        if payload.get("pdf"):
            document = document_text(pages=pdf_pages(payload["pdf"]))
        else:
            document = document_text(text=payload["text"])
        author = self._author()
        work = self.paths.runs / f"intake_{job['id']}"
        jobs.progress(self.store, job["id"], "Finding the red flags in the text")
        statements = split_statements(document, author, work / "split")
        for i, statement in enumerate(statements, start=1):
            jobs.progress(self.store, job["id"], f"Drafting red flag {i} of {len(statements)}")
            item = author_card(statement, author, work / "authors" / statement.id, document=payload["document"],
                               taken=self._taken_ids(), router=self._router(author))
            self._store_item(payload["submission"], item)
        return self._usage(author), getattr(author, "label", "")

    def override_triage(self, session: Session, item_id: int, triage: str) -> int | None:
        """The user disagrees with a triage decision. Returns a job id when a card must be drafted."""
        self._require(session)
        item = self.store.one("SELECT * FROM intake_items WHERE id = ?", item_id)
        if item is None:
            raise AppError("Unknown item.")
        if triage not in ("transactions", "profile", "not_observable"):
            raise AppError("Choose transactions, profile or not observable.")
        self.store.run("UPDATE intake_items SET override = ? WHERE id = ?", triage, item_id)
        if triage == "not_observable":
            self.store.run("UPDATE intake_items SET status = 'not_observable' WHERE id = ? AND status = 'question'",
                           item_id)
            if item["card_id"]:
                self.exclude(session, item["card_id"])
            return None
        if item["card_id"]:
            self.store.run("UPDATE cards SET triage = ? WHERE id = ?", triage, item["card_id"])
            return None
        active = self.item_job(item_id)
        if active is not None and active["state"] in jobs.ACTIVE:
            return active["id"]
        return jobs.submit(self.store, "intake_one", payload={"item": item_id, "triage": triage})

    def answer_triage_question(self, session: Session, item_id: int, observable: bool) -> int | None:
        """The user's yes/no to an uncertain exclusion (R51). Yes drafts a card; no leaves it out."""
        item = self.store.one("SELECT status FROM intake_items WHERE id = ?", item_id)
        if item is None:
            raise AppError("Unknown item.")
        if item["status"] != "question":
            raise AppError("This red flag has no open question.")
        return self.override_triage(session, item_id, "transactions" if observable else "not_observable")

    def run_intake_one_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        from redflag_sim.intake import author_card
        from redflag_sim.intake.extract import Statement

        item = self.store.one("SELECT * FROM intake_items WHERE id = ?", job["payload"]["item"])
        sub = self.store.one("SELECT * FROM submissions WHERE id = ?", item["submission_id"])
        author = self._author()
        note = ("The reviewer decided this red flag is visible in transaction or account data. Draft a card "
                "for its observable core and list in notes what the data cannot show.")
        result = author_card(Statement(f"item{item['id']}", item["statement"], item["citation"]), author,
                             self.paths.runs / f"intake_one_{job['id']}", document=sub["document"],
                             taken=self._taken_ids(), note=note, require_card=True)
        status = result.status if result.card is not None else "needs_attention"
        self.store.run("UPDATE intake_items SET triage = ?, reason = ?, status = ?, card_id = ? WHERE id = ?",
                       result.triage if result.card is not None else job["payload"]["triage"], result.reason,
                       status, result.card.id if result.card else None, item["id"])
        if result.card is not None:
            card = result.card
            if item["tags"]:
                from redflag_sim.intake.author import routing_tags, with_routing
                from redflag_sim.intake.routing import Routing
                from redflag_sim.playbooks import compose

                routing = Routing.from_dict(json.loads(item["tags"]))
                card = with_routing(card, routing, compose(routing_tags(routing)))
            self._add_card(card, triage=result.triage, reason=result.reason, tags=item["tags"])
        return self._usage(author), getattr(author, "label", "")

    # ------------------------------------------------------------------ re-routing (R55)
    def reroute(self, session: Session, card_id: str, meaning: str) -> int:
        """The user changed what the red flag means: route it again (a job, since it calls a model)."""
        self._require(session)
        self._refuse_while_running(card_id)
        if self.card_state(card_id) == "excluded":
            raise NotAllowed("This red flag was excluded.")
        meaning = (meaning or "").strip()
        if not meaning or len(meaning) > 2000:
            raise AppError("Describe the red flag in a sentence or two.")
        return jobs.submit(self.store, "reroute", card_id=card_id, payload={"meaning": meaning})

    def unanswered_questions(self, card_id: str) -> list[str]:
        """Keys of playbook questions added by the last re-route and not answered yet."""
        return list((self.card_tags(card_id) or {}).get("unanswered") or [])

    def run_reroute_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        from redflag_sim.intake.author import routing_tags, with_routing
        from redflag_sim.intake.extract import Statement
        from redflag_sim.intake.routing import Routing
        from redflag_sim.playbooks import compose

        card_id, meaning = job["card_id"], job["payload"]["meaning"]
        card = self.card(card_id)
        old = self.card_tags(card_id)
        old_routing = Routing.from_dict(old) if old else None
        old_keys = {q.key for q in compose(routing_tags(old_routing)).questions}
        author = self._author()
        jobs.progress(self.store, job["id"], "Reading the new meaning")
        routing = self._router(author).route(Statement(card_id, meaning, card.source.citation), card.source.document,
                                             self.paths.runs / f"reroute_{job['id']}")
        playbooks = compose(routing_tags(routing))
        keys_now = [q.key for q in playbooks.questions]
        still_open = [k for k in (old or {}).get("unanswered") or [] if k in keys_now]
        unanswered = list(dict.fromkeys(still_open + [k for k in keys_now if k not in old_keys]))
        record = routing.to_dict() | {"unanswered": unanswered}
        self.store.run("UPDATE cards SET tags = ? WHERE id = ?", json.dumps(record), card_id)
        edited = with_routing(card, routing, playbooks)
        if (edited.tags, edited.playbooks, edited.timeframe) != (card.tags, card.playbooks, card.timeframe):
            self._save_edit(card_id, replace(edited, version=card.version + 1), {"rerouted": True})
        self._audit(card_id, "rerouted", self.card(card_id).version,
                    {"meaning": meaning, "tags": record, "playbooks": playbooks.versions})
        return self._usage(author), getattr(author, "label", "")

    # ------------------------------------------------------------------ stage A
    def model(self) -> str:
        return self.store.setting("model") or model_spec()

    def estimate_stage_a(self, card_id: str | None = None) -> Estimate:
        history = self.store.all(
            "SELECT input_tokens, output_tokens FROM jobs WHERE kind = 'stage_a' AND state = 'done' AND model LIKE ?",
            f"%{self.model()}",
        )
        return estimate("stage_a", self.model(), history, self.store.setting("prices", {}))

    def estimate_intake(self, n_flags: int = 5) -> Estimate:
        return estimate("intake", self.model(), [], self.store.setting("prices", {}), units=n_flags)

    def start_stage_a(self, session: Session, card_id: str) -> int:
        self._require(session)
        if not self.institution_confirmed():
            raise NotAllowed("Set up the institution first.")
        self._refuse_while_running(card_id)
        state = self.card_state(card_id)
        if state not in RUNNABLE:
            raise NotAllowed("Confirm the meaning of the red flag before running the check.")
        self._refuse_unanswered(card_id, "running the check")
        card = self.card(card_id)
        return jobs.submit(self.store, "stage_a", card_id=card_id, payload={"version": card.version})

    def run_stage_a_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        from redflag_sim.stage_a.pipeline import run_stage_a

        card_id = job["card_id"]
        card_dir = self.paths.card_dir(card_id)
        card = self.card(card_id)
        if card.version != job["payload"]["version"]:
            raise AppError("The red flag changed after the check was requested; start it again.")
        installed = [json.loads(r["summary"]) for r in self.store.all(
            "SELECT summary FROM stage_a WHERE card_id = ? ORDER BY card_version DESC", card_id)]
        installed = [x for x in installed if x.get("examples_installed")]
        # Reuse the card's examples unless a parameter value changed since they were written
        # (the pipeline still validates them and asks the example author to fix problems).
        has_examples = any((card_dir / "examples").glob("*.py"))
        reuse = has_examples and (not installed or installed[0].get("params") == _params_snapshot(card))
        author = self._author()
        jobs.progress(self.store, job["id"], "Writing examples and the detector, then checking them")
        result = run_stage_a(
            card_dir, example_model=author, detector_model=author, reuse_examples=reuse,
            work_dir=self.paths.runs / f"{card_id}_v{card.version}_job{job['id']}",
            app_managed=True,
        )
        summary = self._summary(card, result)
        summary["institution"] = _institution_ref(active_profile(self.paths))
        self.store.run(
            "INSERT INTO stage_a(card_id, card_version, passed, summary, created) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(card_id, card_version) DO UPDATE SET passed = excluded.passed, summary = excluded.summary, "
            "created = excluded.created",
            card_id, card.version, int(result.passed), json.dumps(summary), now(),
        )
        detector = card_dir / "detector.sql"
        if result.passed:
            self._set_state(card_id, "stage_a_passed", extra={
                "stage_a_version": card.version, "detector_sha256": sha256_file(detector),
            })
            self._carry_over(card_id, card.version)
        else:
            self._set_state(card_id, "stage_a_failed")
        self._audit(card_id, "stage_a", card.version, {"passed": result.passed, "model": result.model,
                                                      "sweep": summary["sweep"]})
        return self._usage(author), result.model

    def _carry_over(self, card_id: str, version: int) -> list[str]:
        """Carry "agree" answers over to a re-checked version (R65).

        A scenario of ``version`` whose settings and expected result equal those of a
        scenario the user agreed with on an earlier version gets the same answer, marked
        ``carried_from``. Only new or changed scenarios then need an answer.
        """
        agreed: dict[str, int] = {}
        rows = self.store.all("SELECT card_version, key, answer FROM answers WHERE card_id = ? AND kind = 'scenario' "
                              "AND card_version < ? ORDER BY id", card_id, version)
        latest: dict[tuple[int, str], str] = {(r["card_version"], r["key"]): r["answer"] for r in rows}
        for (old_version, key), answer in sorted(latest.items()):
            summary = self.store.one("SELECT summary FROM stage_a WHERE card_id = ? AND card_version = ?",
                                     card_id, old_version)
            if summary is None:
                continue
            for d in json.loads(summary["summary"]).get("scenarios", []):
                if d["id"] != key:
                    continue
                signature = json.dumps([d.get("settings") or {}, d["expected"]], sort_keys=True)
                if answer == "agree":
                    agreed[signature] = old_version
                else:
                    agreed.pop(signature, None)  # a later "disagree" or "not sure" wins
        carried = []
        for s in self.scenarios(card_id):
            signature = json.dumps([s.settings, s.expected], sort_keys=True)
            if signature not in agreed:
                continue
            record = {"kind": "scenario", "scenario": s.id, "answer": "agree", "card_version": version,
                      "carried_from": agreed[signature]}
            self.store.run(
                "INSERT INTO answers(card_id, card_version, kind, key, answer, record, created) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                card_id, version, "scenario", s.id, "agree", json.dumps(record), now(),
            )
            carried.append(s.id)
        if carried:
            self._audit(card_id, "answers_carried_over", version, {"scenarios": carried})
        return carried

    @staticmethod
    def _summary(card: Card, result) -> dict[str, Any]:
        final = result.final_detector
        sweep = result.sweep
        return {
            "passed": result.passed,
            "model": result.model,
            "attempts": len(result.attempts),
            "params": _params_snapshot(card),
            "examples_installed": not result.examples.problems,
            "example_problems": list(result.examples.problems),
            "sweep": sweep.summary() if sweep else None,
            "sweep_rows": [
                {"variant": o.variant.name, "probes": list(o.variant.params), "expected": o.expected,
                 "actual": o.actual, "status": o.status, "edge_question": list(o.ambiguous)}
                for o in (sweep.outcomes if sweep else ())
            ],
            "checks": [{"name": c.name, "passed": c.passed, "findings": list(c.findings)}
                       for c in (final.checks if final else [])],
            "scenarios": [s.to_dict() for s in result.scenarios],
            "questions": [x.to_dict() for x in result.questions],
            # Settings the institution forbade, so they were never checked (R79, advisor 7).
            "not_buildable": [dict(o.variant.settings) for o in (sweep.not_buildable if sweep else ())],
            "uncovered": list(sweep.uncovered) if sweep else [],
        }

    def stage_a_summary(self, card_id: str) -> dict[str, Any] | None:
        """The latest Stage A result for the card's current version."""
        row = self.store.one("SELECT summary FROM stage_a WHERE card_id = ? AND card_version = ?",
                             card_id, self.card(card_id).version)
        return json.loads(row["summary"]) if row else None

    def check_problems(self, card_id: str) -> list[str]:
        """Why the last check on the current version failed, in plain words for the Check page."""
        from redflag_sim.stage_a.scenarios import story_for

        summary = self.stage_a_summary(card_id)
        if not summary:
            return ["The check did not finish. Run it again."]
        card = self.card(card_id)
        words = {"fire": "flagged", "fired": "flagged", "silent": "not flagged"}
        out = [f"The AI's test cases were not usable: {p}" for p in summary.get("example_problems", [])[:3]]
        for row in summary.get("sweep_rows", []):
            if row["status"] != "detector_failure":
                continue
            settings = dict(item.split("=", 1) for item in row["variant"].split(", ") if "=" in item)
            settings = {k: _number_or_text(v) for k, v in settings.items()}
            story = story_for(card, settings, "The main example.")
            out.append(f"{story} The card says this should be {words.get(row['expected'], row['expected'])}; "
                       f"the detector said {words.get(row['actual'], row['actual'])}.")
        for check in summary.get("checks", []):
            if not check["passed"]:
                label = {"background": "It flagged ordinary bank activity",
                         "over_citation": "It pointed at transactions that are not part of the red flag"}
                out.append(f"{label.get(check['name'], check['name'])}: {'; '.join(check['findings'])}")
        return out or ["The detector could not be written. Run the check again."]

    def detector_sql(self, card_id: str) -> str:
        path = self.paths.card_dir(card_id) / "detector.sql"
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def scenarios(self, card_id: str) -> list[Scenario]:
        summary = self.stage_a_summary(card_id) or {}
        return [Scenario.from_dict(d) for d in summary.get("scenarios", [])]

    def questions(self, card_id: str) -> list[EdgeQuestion]:
        summary = self.stage_a_summary(card_id) or {}
        return [EdgeQuestion.from_dict(d) for d in summary.get("questions", [])]

    # ------------------------------------------------------------------ stage B runs
    def runnable_cards(self) -> list[ApprovedCard]:
        """Approved cards a run can use now: unchanged since approval and runnable at this institution."""
        unavailable = self.unrunnable_cards()
        return [c for c in list_approved_cards(self.paths) if c.card_id not in unavailable]

    def estimate_run(self, n_episodes: int) -> Estimate:
        """The cost of ``n_episodes``, measured per episode from finished first runs (not resumptions)."""
        history = []
        for row in self.store.all("SELECT payload, input_tokens, output_tokens FROM jobs WHERE kind = 'stage_b' "
                                  "AND state = 'done' AND model LIKE ?", f"%{self.model()}"):
            payload = json.loads(row["payload"])
            n = int(payload.get("n_episodes") or 0)
            if n < 1 or payload.get("resume") or not row["input_tokens"]:
                continue
            history.append({"input_tokens": row["input_tokens"] // n,
                            "output_tokens": (row["output_tokens"] or 0) // n})
        return estimate("stage_b", self.model(), history, self.store.setting("prices", {}),
                        units=max(1, int(n_episodes)))

    def _refuse_active_run(self) -> None:
        if self.store.one("SELECT id FROM jobs WHERE kind = 'stage_b' AND state IN ('queued', 'running') LIMIT 1"):
            raise NotAllowed("A run is already queued or running. Wait for it to finish, then start the next one.")

    def _refuse_unusable_flags(self, flag_ids: list[str]) -> None:
        runnable = {c.card_id for c in self.runnable_cards()}
        unavailable = self.unrunnable_cards()
        approved = {r["id"] for r in self.store.all("SELECT id FROM cards WHERE state = 'approved'")}
        problems = []
        for flag_id in flag_ids:
            if flag_id in runnable:
                continue
            if flag_id in unavailable:
                problems.append(f"{flag_id} can't run at this institution: " + " ".join(unavailable[flag_id]))
            elif flag_id in approved:
                problems.append(f"{flag_id} changed since it was approved; check and approve it again.")
            else:
                problems.append(f"{flag_id} can't be used: it isn't approved.")
        if problems:
            raise NotAllowed(" ".join(problems))

    def start_run(self, session: Session, *, flag_ids: list[str], n_episodes: int, period_start: date,
                  period_end: date, max_flags: int = 2, segment_ids: list[str] | None = None,
                  left_out: Mapping[str, Sequence[str]] | None = None) -> str:
        """Check the request, record the run and queue its job. Returns the new ``run_id``.

        ``segment_ids``: the approved customer segments to draw customers from (R94); an empty
        list is refused. ``None`` keeps the default background of runs before segments.
        ``left_out``: per red flag, chosen segments it must not be placed in (a "No" to a
        widening offer, R92a). See ``segment_run_gate`` for the checks.
        """
        from redflag_sim.stage_b.spec import RunSpec, SegmentRef, SpecError

        self._require(session)
        if not self.institution_confirmed():
            raise NotAllowed("Set up the institution first.")
        self._refuse_active_run()
        flag_ids = list(dict.fromkeys(flag_ids or []))
        if not flag_ids:
            raise AppError("Choose at least one red flag.")
        if not 1 <= int(n_episodes) <= MAX_EPISODES:
            raise AppError(f"Choose at least 1 and at most {MAX_EPISODES} episodes.")
        if not 1 <= int(max_flags) <= 3:
            raise AppError("An episode can have 1 to 3 red flags.")
        if period_end <= period_start:
            raise AppError("The test period ends before it starts.")
        from redflag_sim.stage_b.allocate import first_window_day

        if period_end < first_window_day(period_start, HISTORY_MONTHS) + timedelta(days=27):
            raise AppError(
                f"The test period is too short. Each episode needs {HISTORY_MONTHS} months of ordinary account "
                "history inside the period before its red flag, and the red flags need room after that. Choose a "
                f"period of at least {MIN_PERIOD_MONTHS} months (12 is the default).")
        self._refuse_unusable_flags(flag_ids)
        refs: tuple[SegmentRef, ...] = ()
        left: dict[str, list[str]] = {}
        if segment_ids is not None:
            templates, left = self.segment_run_gate(flag_ids, segment_ids, left_out)
            refs = tuple(SegmentRef(t.segment_id, t.version, t.sha256())
                         for t in sorted(templates, key=lambda t: t.segment_id))
        elif left_out:
            raise AppError("Choose the customer segments before leaving red flags out of them.")
        run_id = new_run_id()
        try:
            spec = RunSpec(run_id=run_id, flag_ids=tuple(flag_ids), n_episodes=int(n_episodes),
                           period_start=period_start, period_end=period_end, seed=secrets.randbelow(2**31),
                           max_flags=int(max_flags), segments=refs)
        except SpecError as exc:
            raise AppError(str(exc)) from None
        run_dir = self.paths.runs / f"stage_b_{run_id}"
        self.store.run("INSERT INTO runs(run_id, spec, run_dir, status, created, left_out, gate) "
                       "VALUES (?, ?, ?, 'queued', ?, ?, ?)",
                       run_id, json.dumps(spec.to_dict()), str(run_dir), now(), json.dumps(left),
                       json.dumps(self._run_gate(bool(refs))))
        job_id = jobs.submit(self.store, "stage_b",
                             payload={"run_id": run_id, "n_episodes": spec.n_episodes, "resume": False})
        self.store.run("UPDATE runs SET job_id = ? WHERE run_id = ?", job_id, run_id)
        self._audit(run_id, "run_started", 0, {"spec": spec.to_dict(), "left_out": left, "by": getpass.getuser()})
        return run_id

    def _run_gate(self, segmented: bool) -> dict[str, Any]:
        """What a queued run was let through under: the institution and, with segments, the settled
        check key of every approved detector, template and the institution (R96)."""
        institution = active_profile(self.paths)
        key = self._current_check()[0] if segmented else None
        return {"institution": [institution.version, institution.sha256()], "check_key": key}

    def _gate_problem(self, row: dict[str, Any]) -> str | None:
        """Why a run that never started can't start now: what it would use is not what passed its gate.

        Runs whose pins exist (``spec.json``) already started under the gate; a resume rests on those
        pins (R88). Runs recorded before the gate was stored have nothing to compare.
        """
        raw = row.get("gate")
        if not raw or (Path(row["run_dir"]) / "spec.json").is_file():
            return None
        gate = json.loads(raw)
        then = self._run_gate(gate.get("check_key") is not None)
        if then["institution"] != gate["institution"]:
            return ("The institution's settings changed after this run was queued, so it was never checked under "
                    "them. Start a new run.")
        if then["check_key"] != gate["check_key"]:
            return ("The approved red flags or customer segments changed after this run was queued, so what it "
                    "would use now never passed the segment check. Start a new run.")
        return None

    def resume_run(self, session: Session, run_id: str) -> int:
        """Queue a new job for a failed or stopped run; finished episodes are kept. Returns the job id."""
        self._require(session)
        if not self.institution_confirmed():
            raise NotAllowed("Set up the institution first.")
        row = self.run(run_id)
        if row["status"] not in RESUMABLE:
            raise NotAllowed("Only a run that stopped or failed can be resumed.")
        if row["summary"].get("resumable") is False:
            raise NotAllowed("Resuming can't fix what stopped this run. Start a new run instead.")
        self._refuse_active_run()
        pinned = Path(row["run_dir"]) / "institution.json"
        if pinned.is_file():
            then = json.loads(pinned.read_text(encoding="utf-8")).get("sha256")
            if then != active_profile(self.paths).sha256():
                raise NotAllowed("This run was started with different institution settings, so it can't be "
                                 "resumed. Start a new run instead.")
        job_id = jobs.submit(self.store, "stage_b",
                             payload={"run_id": run_id, "n_episodes": row["spec"]["n_episodes"], "resume": True})
        self.store.run("UPDATE runs SET job_id = ?, status = 'queued', finished = NULL WHERE run_id = ?",
                       job_id, run_id)
        self._audit(run_id, "run_resumed", 0, {"by": getpass.getuser(), "job": job_id})
        return job_id

    def run_stage_b_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        from redflag_sim.stage_a.backends import BackendError
        from redflag_sim.stage_b.accept import ApprovedDetector
        from redflag_sim.stage_b.allocate import AllocationError
        from redflag_sim.stage_b.pipeline import RunError, run_stage_b
        from redflag_sim.stage_b.spec import RunSpec

        run_id = job["payload"]["run_id"]
        row = self.run(run_id)
        self.store.run("UPDATE runs SET status = 'running' WHERE run_id = ?", run_id)
        spec = RunSpec.from_dict(row["spec"])
        problem = self._gate_problem(row)
        if problem:
            self._end_run(run_id, "failed", {"message": problem, "resumable": False})
            raise AppError(problem)
        try:  # exactly the pinned versions, never the latest (R88)
            segments = self.pinned_segments(spec.segments)
        except AppError as exc:
            message = f"This run can't go on: {exc}"
            self._end_run(run_id, "failed", {"message": message, "resumable": False})
            raise AppError(message) from None
        author = self._author()
        model = getattr(author, "spec", "") or self.model()
        approved = [ApprovedDetector.from_approved(a) for a in list_approved_cards(self.paths)]
        try:
            result = run_stage_b(
                spec, approved, author, Path(row["run_dir"]), institution=active_profile(self.paths),
                model=model, backend=getattr(author, "label", ""),
                on_progress=lambda text: jobs.progress(self.store, job["id"], text),
                unavailable=self.unrunnable_cards(), segments=segments, left_out=row["left_out"],
                **self._stage_b_overrides,
            )
        except RunError as exc:
            message = f"This run can't go on: {exc}."
            self._end_run(run_id, "failed", {"message": message})
            raise AppError(message) from None
        except AllocationError as exc:
            message = (f"This run can't be planned: {exc}. Start a new run with a longer test period "
                       "or fewer episodes.")
            self._end_run(run_id, "failed", {"message": message, "resumable": False})
            raise AppError(message) from None
        except BackendError as exc:
            message = f"The model call failed: {exc}. Finished episodes are kept; resume to finish the rest."
            self._end_run(run_id, "stopped", {"message": message})
            raise AppError(message) from None
        except Exception as exc:
            if _is_model_provider_error(exc):
                message = (f"Couldn't reach the AI model ({type(exc).__name__}: {exc}). Check your internet "
                           "connection, then resume: finished episodes are kept.")
                self._end_run(run_id, "stopped", {"message": message})
                raise AppError(message) from None
            self._end_run(run_id, "failed", {"message": f"Something went wrong: {type(exc).__name__}: {exc}. "
                                                        "Finished episodes are kept; resume to try again."})
            raise
        self.finish_run(run_id, result)
        return self._usage(author), model

    @staticmethod
    def _run_summary(result) -> dict[str, Any]:
        """What a finished run made and what went wrong, in plain words (stored on the run row)."""
        from redflag_sim.stage_b.accept import cards_needing_review
        from redflag_sim.stage_b.report import RELAXATION_WORDS

        planned = len(result.records)
        run_json = result.run_dir / "run.json"
        if run_json.is_file():
            planned = int(json.loads(run_json.read_text(encoding="utf-8")).get("slots", planned))
        quarantined = []
        masked = []
        for r in result.records:
            if not r.accepted:
                why = "; ".join(r.reasons) or "no reason recorded"
                quarantined.append(f"{r.episode_id} ({', '.join(r.slot.flag_ids)}): {r.status}. {why}")
            masked += [f"{r.episode_id}: {m['flag_id']} is not scored ({m['reason']})" for m in r.masked]
        review = cards_needing_review(
            [(r.slot.index, f) for r in result.records for f in (*r.quarantined_flags, *r.detector_errors)])
        return {
            "accepted": len(result.accepted),
            "planned": planned,
            "relaxations": [f"{RELAXATION_WORDS.get(x.kind, x.kind)}: {x.detail}" for x in result.relaxations],
            "quarantined": quarantined,
            "masked": masked,
            "needs_review": list(review),
            "problems": list(result.problems),
            "message": " ".join(result.problems),
        }

    def finish_run(self, run_id: str, result) -> None:
        """Record a ``RunResult`` on the run row (from the job, or from ``redflag-sim run``)."""
        self._end_run(run_id, result.status, self._run_summary(result))

    def _end_run(self, run_id: str, status: str, summary: dict[str, Any]) -> None:
        self.store.run("UPDATE runs SET status = ?, summary = ?, finished = ? WHERE run_id = ?",
                       status, json.dumps(summary), now(), run_id)
        self._audit(run_id, "run_finished", 0, {"status": status})

    def record_cli_run(self, spec, run_dir: Path, left_out: Mapping[str, Sequence[str]] | None = None) -> None:
        """``redflag-sim run`` records its run too (no job), so the app lists it."""
        from redflag_sim.stage_b.pipeline import left_out_record

        self.store.run(
            "INSERT INTO runs(run_id, spec, run_dir, status, created, left_out) VALUES (?, ?, ?, 'running', ?, ?) "
            "ON CONFLICT(run_id) DO UPDATE SET status = 'running', finished = NULL, job_id = NULL",
            spec.run_id, json.dumps(spec.to_dict()), str(run_dir), now(), json.dumps(left_out_record(left_out)))

    def end_cli_run(self, run_id: str, status: str, message: str) -> None:
        self._end_run(run_id, status, {"message": message})

    def _sync_run(self, row: dict[str, Any]) -> dict[str, Any]:
        """A queued or running run whose job is gone (the app stopped, or the job failed outside the
        pipeline) reads ``stopped`` and can be resumed."""
        if row["status"] in RUN_ACTIVE and row["job_id"] is not None:
            job = self.store.one("SELECT state, error FROM jobs WHERE id = ?", row["job_id"])
            if job is not None and job["state"] == "running" and row["status"] == "queued":
                self.store.run("UPDATE runs SET status = 'running' WHERE run_id = ?", row["run_id"])
                row["status"] = "running"
            elif job is None or job["state"] in ("failed", "done"):
                closed = job is None or job["error"] in ("", jobs.CRASH_MESSAGE, jobs.CLOSED_MESSAGE)
                message = STOPPED_MESSAGE if closed else f"{job['error']} Finished episodes are kept; resume " \
                                                         "to finish the rest."
                self._end_run(row["run_id"], "stopped", {"message": message})
                row = self.store.one("SELECT * FROM runs WHERE run_id = ?", row["run_id"]) or row
        out = dict(row)
        out["spec"] = json.loads(row["spec"]) if isinstance(row["spec"], str) else row["spec"]
        out["summary"] = json.loads(row["summary"] or "{}") if isinstance(row["summary"], str) else row["summary"]
        out["message"] = out["summary"].get("message", "")
        raw = row.get("left_out")
        out["left_out"] = (json.loads(raw or "{}") if isinstance(raw, str) or raw is None else raw)
        return out

    def runs(self) -> list[dict[str, Any]]:
        """Every run, newest first."""
        return [self._sync_run(r) for r in self.store.all("SELECT * FROM runs ORDER BY created DESC, run_id DESC")]

    def run(self, run_id: str) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM runs WHERE run_id = ?", run_id)
        if row is None:
            raise AppError(f"There is no run {run_id!r}.")
        return self._sync_run(row)

    def _bundle_dir(self, run_id: str) -> Path | None:
        row = self.run(run_id)
        bundle = Path(row["run_dir"]) / "bundle"
        return bundle if row["status"] in FINISHED and bundle.is_dir() else None

    def run_report(self, run_id: str) -> str:
        """The run's ``report.md`` (in the bundle, or in the run directory when no bundle was written)."""
        run_dir = Path(self.run(run_id)["run_dir"])
        for path in (run_dir / "bundle" / "report.md", run_dir / "report.md"):
            if path.is_file():
                return path.read_text(encoding="utf-8")
        return ""

    def run_download(self, session: Session, run_id: str, kind: str, *, confirmed: bool = False) -> tuple[str, bytes]:
        """One of the three zips (``downloads.KINDS``); the answer key needs ``confirmed``. Audited."""
        self._require(session)
        if kind not in downloads.KINDS:
            raise AppError("Unknown download.")
        if kind == "answer" and not confirmed:
            raise NotAllowed("Please confirm that you will keep the answer key away from the system being tested.")
        bundle = self._bundle_dir(run_id)
        if bundle is None:
            raise NotAllowed("This run hasn't finished with test data to download.")
        data = downloads.zip_folder(bundle, kind)
        self._audit(run_id, "run_downloaded", 0, {"kind": kind})
        return downloads.download_filename(run_id, kind), data

    # ------------------------------------------------------------------ answers
    def answers(self, card_id: str, version: int | None = None) -> list[dict[str, Any]]:
        version = self.card(card_id).version if version is None else version
        rows = self.store.all("SELECT * FROM answers WHERE card_id = ? AND card_version = ? ORDER BY id",
                              card_id, version)
        for r in rows:
            r["record"] = json.loads(r["record"])
        return rows

    def latest_answers(self, card_id: str, kind: str) -> dict[str, str]:
        return {r["key"]: r["answer"] for r in self.answers(card_id) if r["kind"] == kind}

    def _record_answer(self, card_id: str, version: int, kind: str, key: str, effect: q.AnswerEffect) -> None:
        # The answer's effects land first, so a recorded answer never stands for an edit that failed.
        if effect.user_example is not None:
            q.save_user_example(self.paths.card_dir(card_id), effect.user_example)
        if effect.card is not None and effect.card.version != version:
            self._save_edit(card_id, effect.card, {"from_answer": effect.record})
        self.store.run(
            "INSERT INTO answers(card_id, card_version, kind, key, answer, record, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
            card_id, version, kind, key, effect.record["answer"], json.dumps(effect.record), now(),
        )
        self._audit(card_id, f"answer_{kind}", version, effect.record)

    def edge_records(self, card_id: str) -> list[dict[str, Any]]:
        """Edge answers that count now: this version's, plus exclusions from earlier versions.

        An exclusion ("leave this case out") stays valid after the card changes, so a
        narrowed range does not bring the same question back.
        """
        current = self.card(card_id).version
        rows = self.store.all("SELECT * FROM answers WHERE card_id = ? AND kind = 'edge' ORDER BY id", card_id)
        return [json.loads(r["record"]) for r in rows
                if r["card_version"] == current or r["answer"] == "excluded"]

    def _behavior_open(self, session: Session, card_id: str) -> Card:
        self._require(session)
        self._refuse_while_running(card_id)
        if self.card_state(card_id) != "behavior_review":
            raise NotAllowed("Run the check first; the examples to review come from it.")
        return self.card(card_id)

    def answer_scenario(self, session: Session, card_id: str, scenario_id: str, answer: str, *,
                        wrong_part: str | None = None, ref: str | None = None, value: Any = None) -> None:
        card = self._behavior_open(session, card_id)
        scenario = next((s for s in self.scenarios(card_id) if s.id == scenario_id), None)
        if scenario is None:
            raise AppError("Unknown example.")
        try:
            effect = q.answer_scenario(card, scenario, answer, wrong_part=wrong_part, ref=ref, value=value)
        except (ValueError, CardError) as exc:
            raise AppError(str(exc)) from None
        self._record_answer(card_id, card.version, "scenario", scenario_id, effect)

    def _question(self, card_id: str, question_id: str) -> EdgeQuestion:
        question = next((x for x in self.questions(card_id) if x.id == question_id), None)
        if question is None:
            raise AppError("Unknown question.")
        return question

    def unresolved_questions(self, card_id: str) -> list[EdgeQuestion]:
        """Edge questions still unanswered (or "not sure"); the app shows these before scenarios (R65)."""
        return q.unresolved(self.questions(card_id), self.edge_records(card_id))

    def edge_answer_changes_card(self, card_id: str, question_id: str, answer: str) -> bool:
        """Whether this edge answer would change the card (and so send it back to the check)."""
        card = self.card(card_id)
        question = self._question(card_id, question_id)
        try:
            if answer == "excluded":
                return q.exclude_edge(card, question).rerun
            return q.answer_edge(card, question, answer).rerun
        except (ValueError, CardError):
            return False

    def answer_edge(self, session: Session, card_id: str, question_id: str, answer: str, *,
                    confirm_change: bool = False) -> None:
        """Answer an edge question. An answer that changes the card needs ``confirm_change`` (R65)."""
        card = self._behavior_open(session, card_id)
        try:
            effect = q.answer_edge(card, self._question(card_id, question_id), answer)
        except (ValueError, CardError) as exc:
            raise AppError(str(exc)) from None
        if effect.rerun and not confirm_change:
            raise ChangeNeedsConfirmation()
        self._record_answer(card_id, card.version, "edge", question_id, effect)

    def exclude_edge(self, session: Session, card_id: str, question_id: str,
                     new_range: tuple[float, float] | None = None, *, confirm_change: bool = False) -> None:
        card = self._behavior_open(session, card_id)
        try:
            effect = q.exclude_edge(card, self._question(card_id, question_id), new_range)
        except CardError as exc:
            raise AppError(str(exc)) from None
        if effect.rerun and not confirm_change:
            raise ChangeNeedsConfirmation()
        self._record_answer(card_id, card.version, "edge", question_id, effect)

    # ------------------------------------------------------------------ approval
    def approval_blockers(self, card_id: str) -> list[str]:
        """Why the card cannot be approved now (empty: it can)."""
        row = self._row(card_id)
        card = self.card(card_id)
        if jobs.active_for(self.store, card_id):
            return ["A check is still running."]
        if row["state"] != "behavior_review":
            return ["The check has not passed on the current version of this red flag."]
        blockers = [f"Answer on Meaning: {text}" for text in self.unanswered(card_id)]
        summary = self.stage_a_summary(card_id)
        if not summary or not summary.get("passed") or row["stage_a_version"] != card.version:
            blockers.append("The check has not passed on the current version of this red flag.")
        detector = self.paths.card_dir(card_id) / "detector.sql"
        if not detector.is_file() or sha256_file(detector) != row["detector_sha256"]:
            blockers.append("The detector changed after the check ran; run the check again.")
        answered = self.latest_answers(card_id, "scenario")
        for s in self.scenarios(card_id):
            if answered.get(s.id) is None:
                blockers.append(f"Example not answered yet: {s.story}")
            elif answered[s.id] == "not_sure":
                blockers.append(f"You were not sure about: {s.story}")
            elif answered[s.id] == "disagree":
                blockers.append(f"You disagreed with: {s.story} Change the card so that it matches.")
        for question in self.unresolved_questions(card_id):
            blockers.append(f"Edge question not settled: {question.text}")
        return blockers

    def approve(self, session: Session, card_id: str) -> dict[str, Any]:
        """The human approval. Freezes the card version and the detector hash, and writes the audit record."""
        self._require(session)
        blockers = self.approval_blockers(card_id)
        if blockers:
            raise NotAllowed("Not ready to approve: " + " ".join(blockers))
        card = self.card(card_id)
        detector = self.paths.card_dir(card_id) / "detector.sql"
        digest = sha256_file(detector)
        summary = self.stage_a_summary(card_id) or {}
        record = {
            "card_version": card.version,
            "detector_sha256": digest,
            "answers": [r["record"] for r in self.answers(card_id)],
            "sweep": summary.get("sweep"),
            "checks": summary.get("checks"),
            "model": summary.get("model"),
            "institution": summary.get("institution"),
            "approved_by": getpass.getuser(),
            "approved_at": now(),
        }
        self._set_state(card_id, "approve", extra={"approved_version": card.version, "approved_sha256": digest})
        self._audit(card_id, "approved", card.version, record)
        self.queue_segment_checks()  # the new detector against every approved segment (R96)
        return record

    # ------------------------------------------------------------------ audit + export
    def _audit(self, card_id: str, event: str, version: int, record: dict[str, Any]) -> None:
        self.store.run("INSERT INTO audit(card_id, event, card_version, record, created) VALUES (?, ?, ?, ?, ?)",
                       card_id, event, version, json.dumps(record, default=str), now())

    def audit(self, card_id: str) -> list[dict[str, Any]]:
        rows = self.store.all("SELECT * FROM audit WHERE card_id = ? ORDER BY id", card_id)
        for r in rows:
            r["record"] = json.loads(r["record"])
        return rows

    def evidence_pack(self, card_id: str) -> bytes:
        card = self.card(card_id)
        all_answers = self.store.all("SELECT * FROM answers WHERE card_id = ? ORDER BY id", card_id)
        return build_pack(
            self.paths.card_dir(card_id), card_id=card_id, version=card.version,
            approved_sha256=self._row(card_id)["approved_sha256"],
            stage_a=self.stage_a_summary(card_id),
            answers=[{**a, "record": json.loads(a["record"])} for a in all_answers],
            audit=self.audit(card_id),
        )

    # ------------------------------------------------------------------ institution
    def institution(self) -> Profile:
        """The saved profile, or the default when none is saved (a corrupt file raises ``ProfileError``)."""
        path = self.paths.institution
        return load_profile(path) if path.is_file() else Profile.default()

    def institution_confirmed(self) -> bool:
        return bool(self.store.setting("institution_confirmed", False))

    def save_institution(self, session: Session, profile: Profile) -> int:
        """Save a changed profile as the next version (R78). Returns the new version."""
        self._require(session)
        self._refuse_institution_change()
        old = self.institution() if self.paths.institution.is_file() else None
        if old is not None and old.sha256() == profile.sha256():
            raise NotAllowed("Nothing to save: nothing changed.")
        return self._write_institution(profile, old, "institution_saved")

    def reset_institution(self, session: Session) -> int:
        """Replace the saved profile (even an unreadable one) with the defaults, as the next version."""
        self._require(session)
        self._refuse_institution_change()
        try:
            old = self.institution() if self.paths.institution.is_file() else None
        except ProfileError:
            old = None
        return self._write_institution(Profile.default(), old, "institution_reset")

    def _refuse_institution_change(self) -> None:
        if self.store.one("SELECT id FROM jobs WHERE state IN ('queued', 'running') LIMIT 1"):
            raise NotAllowed("A check or a test-data run is running; wait for it to finish, then save.")

    def _write_institution(self, profile: Profile, old: Profile | None, event: str) -> int:
        """Save ``profile`` as the next version. Versions never repeat (R77, R78): the counter in the
        store survives a missing or unreadable file."""
        last = max(self.store.setting("institution_version", 0), old.version if old is not None else 0)
        version = last + 1
        new = profile.with_version(version)
        save_profile(new, self.paths.institution)
        self.store.set_setting("institution_version", version)
        self._audit("institution", event, version, {
            "old": old.to_dict() if old is not None else None,
            "new": new.to_dict(),
            "saved_by": getpass.getuser(),
        })
        self._institution_changed_segments(new)  # R96a, then a fresh check (R96)
        return version

    def confirm_institution(self, session: Session) -> None:
        """"Use these settings" (R81): saves the defaults if nothing is saved, then opens checks."""
        self._require(session)
        if not self.paths.institution.is_file():
            self.save_institution(session, Profile.default())
        self.store.set_setting("institution_confirmed", True)
        self._audit("institution", "institution_confirmed", self.institution().version, {"by": getpass.getuser()})

    def institution_change_effects(self, profile: Profile) -> dict[str, list[str]]:
        """Approved cards that ``profile`` would make unrunnable, with reasons (shown before saving, R82)."""
        current = self.unrunnable_cards()
        out = {}
        for row in self.store.all("SELECT id FROM cards WHERE state = 'approved' ORDER BY id"):
            if row["id"] in current:
                continue
            try:
                reasons = unrunnable(self.card(row["id"]), profile)
            except (CardError, OSError):
                continue
            if reasons:
                out[row["id"]] = reasons
        return out

    def recheck_advised(self, card_id: str) -> str | None:
        """Why the card's check should be run again under today's profile (``None``: no need).

        Settings the institution forbade when the check ran were never tested. When today's
        profile allows one of them, the frozen detector would meet it in episodes untested.
        The card is not reopened (R79); this is advice shown on its page.
        """
        summary = self.stage_a_summary(card_id) or {}
        then = (summary.get("institution") or {}).get("sha256")
        current = active_profile(self.paths)
        if not summary.get("not_buildable") or then == current.sha256():
            return None
        card = self.card(card_id)
        if any(variant_forbidden(card, current, s) is None for s in summary["not_buildable"]):
            return ("The institution's settings changed since this red flag was checked, and some test cases "
                    "that could not be built then can be now. Run the check again.")
        return None

    def range_warnings(self, card_id: str) -> list[str]:
        """Variation ranges that run past a limit; episodes avoid those values (the card is unchanged)."""
        return range_conflicts(self.card(card_id), active_profile(self.paths))

    def unrunnable_cards(self) -> dict[str, list[str]]:
        """Approved cards this institution can't run, with plain reasons (R80)."""
        institution = active_profile(self.paths)
        out = {}
        for row in self.store.all("SELECT id FROM cards WHERE state = 'approved' ORDER BY id"):
            try:
                reasons = unrunnable(self.card(row["id"]), institution)
            except (CardError, OSError):
                continue
            if reasons:
                out[row["id"]] = reasons
        return out

    # ------------------------------------------------------------------ settings
    def settings_view(self) -> dict[str, Any]:
        """What the Settings page shows. Keys appear only as "set" / "not set"."""
        return {
            "keys": {p: ("set" if is_set else "not set") for p, is_set in keys.key_status().items()
                     if p not in keys.INTERNAL},
            "model": self.model(),
            "backend": self.store.setting("backend") or "deepagents",
            "prices": self.store.setting("prices", {}),
        }

    def set_api_key(self, session: Session, provider: str, value: str) -> None:
        self._require(session)
        try:
            keys.set_key(provider, value)
        except keys.KeyStoreError as exc:
            raise AppError(str(exc)) from None

    def set_model(self, session: Session, spec: str) -> None:
        self._require(session)
        spec = spec.strip()
        if not spec or len(spec) > 200:
            raise AppError("Enter a model such as openai:gpt-6.1-sol.")
        self.store.set_setting("model", spec)

    def set_price(self, session: Session, model: str, input_per_mtok: float, output_per_mtok: float) -> None:
        self._require(session)
        if input_per_mtok < 0 or output_per_mtok < 0:
            raise AppError("Prices cannot be negative.")
        prices = self.store.setting("prices", {})
        prices[model] = {"input_per_mtok": float(input_per_mtok), "output_per_mtok": float(output_per_mtok)}
        self.store.set_setting("prices", prices)

    # ------------------------------------------------------------------ jobs
    def job(self, job_id: int) -> dict[str, Any] | None:
        return jobs.get(self.store, job_id)

    def recent_jobs(self, limit: int = 10) -> list[dict[str, Any]]:
        return self.store.all("SELECT id, kind, card_id, state, progress, error, created, finished FROM jobs "
                              "ORDER BY id DESC LIMIT ?", limit)

    def recover_jobs(self) -> int:
        return jobs.recover(self.store)


def new_run_id() -> str:
    """``run_<UTC timestamp>_<4 random hex>``: unique, and says nothing about the red flags."""
    return f"run_{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{secrets.token_hex(2)}"


def _institution_ref(profile: Profile) -> dict[str, Any]:
    return {"version": profile.version, "sha256": profile.sha256()}


def list_approved_cards(paths: AppPaths | None = None) -> list[ApprovedCard]:
    """Approved cards whose files still match what was approved (the run guard used by Stage B).

    A card is returned only if its state is approved, its ``card.yaml`` version is the
    approved version, the SHA-256 of ``detector.sql`` matches the hash recorded at approval,
    and the institution profile offers the types its conditions count (R80).
    """
    paths = paths or AppPaths.default()
    store = Store(paths.db)
    institution = active_profile(paths)
    out = []
    for row in store.all("SELECT * FROM cards WHERE state = 'approved' ORDER BY id"):
        card_dir = paths.card_dir(row["id"])
        detector = card_dir / "detector.sql"
        try:
            card = load_card(card_dir)
        except (CardError, OSError):
            continue
        version = card.version
        if unrunnable(card, institution):  # R80: Stage B leaves it out; the card stays approved
            continue
        if version != row["approved_version"] or not detector.is_file():
            continue
        digest = sha256_file(detector)
        if digest != row["approved_sha256"]:
            continue
        out.append(ApprovedCard(row["id"], version, card_dir, detector, digest))
    return out
