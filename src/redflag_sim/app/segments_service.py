"""Customer segments in the app: store, approve, check and the run gate (R83, R88, R92a, R94, R96).

``SegmentsMixin`` is part of ``Service`` (kept in its own module so ``service.py`` stays
readable); it uses the service's store, session check and audit trail.

- **Versions.** Each saved template is a frozen row ``(segment_id, version)`` in ``segments``
  with state ``draft``, ``approved``, ``needs_review`` (an institution change broke it, R96a) or
  ``retired`` (a newer version was approved). Saving or adjusting always makes a new draft
  version; approving the latest draft retires earlier approved versions. Runs pin versions and
  load exactly those on resume, whatever their state now (R88).
- **Checks (R96).** A check always covers every approved detector (``list_approved_cards``) and
  every approved template, each alone and all of them mixed ("mixed with the other approved
  segments"); it is never run over a subset. Approving a card or a template, or saving the
  institution, queues one ``segment_check`` job for that combination. ``segment_checks`` holds
  **one row per check key** (all approved detectors, all approved template versions, the
  institution): ``result`` is ``pending``, ``passed``, ``clashes`` or ``failed``; ``detail``
  (JSON) holds the job, what was checked and every clash (flag, segments of the population,
  kind, example) or the error. ``flag_id`` / ``segment_id`` / ``segment_version`` stay empty (a
  row covers every card and template). A settled row (``passed`` / ``clashes``) is never
  overwritten: earlier checked combinations stay recorded.
- **Run gate.** A run on chosen segments S needs each approved, offers widening for a red flag
  whose activity a segment lacks (``NeedsWidening``, R92a) before any other fit refusal, then
  refuses a red flag left in no segment, then needs the all-approved key settled with no clash
  whose population includes a segment of S. A mixed-population clash names every approved
  segment, so it blocks every run; a clash of an unchosen segment alone doesn't. A population
  clash (``fires_on_ordinary``, ``detector_error``) of any approved detector counts, chosen or not
  (Stage B's final check runs them all); a replay clash (``cites_ordinary``, ``replay_failed``,
  ``positive_silent``) counts only when the run selects that card and doesn't leave it out of
  every segment the clash names. A missing or
  failed check is queued (in the app; the CLI only refuses) and the run refused meanwhile.
"""

from __future__ import annotations

import getpass
import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import TYPE_CHECKING, Any

from redflag_sim.app import jobs
from redflag_sim.app.errors import AppError, NotAllowed, Session
from redflag_sim.app.store import now
from redflag_sim.institution_runtime import active_profile
from redflag_sim.segments import fit
from redflag_sim.segments.builtin import BUILTIN
from redflag_sim.segments.template import (
    Range,
    SegmentTemplate,
    TemplateError,
    validate_template,
)
from redflag_sim.segments.vocabulary import SETTINGS, SHARE_KEYS
from redflag_sim.world.codes import CODES

if TYPE_CHECKING:
    from redflag_sim.app.service import ApprovedCard
    from redflag_sim.app.store import AppPaths, Store
    from redflag_sim.cards import Card
    from redflag_sim.stage_a.backends import AuthorBackend
    from redflag_sim.stage_b.spec import SegmentRef
    from redflag_sim.world.institution import Profile

__all__ = ["ABOUT_KINDS", "NeedsWidening", "Preview", "SegmentsMixin", "WideningOffer"]

#: The institution's kind (R83): community bank or credit union, regional bank, large or global bank.
ABOUT_KINDS = ("community", "regional", "large")
MAX_ABOUT_LINES = 20
MAX_ABOUT_CHARS = 200
MAX_SEGMENT_NAME, MAX_SEGMENT_DESCRIPTION = 80, 400
#: Segment ids are short, lower-case and plain (they never reach an observable column).
SEGMENT_ID = re.compile(r"[a-z][a-z0-9_]{1,47}")
SEGMENT_STATES = ("draft", "approved", "needs_review", "retired")
#: Check results that settle a check key; ``pending`` and ``failed`` don't.
FINAL = ("passed", "clashes")
#: Clash phases (``Clash.phase``). A population clash blocks every run on its segments, selected card
#: or not: the detector fires (or errors) on ordinary customers, so Stage B's final check would fail. A
#: replay clash blocks only a run that could plant that card in that segment (R96). Clashes stored by
#: checks from before the phase was recorded have none and count as population clashes.
POPULATION_PHASE, REPLAY_PHASE = "population", "replay"
#: The year a preview customer is generated over.
PREVIEW_PERIOD = (date(2025, 1, 1), date(2025, 12, 31))
_KIND_ORDER = (*CODES, fit.FOREIGN)


@dataclass(frozen=True)
class WideningOffer:
    """A chosen segment lacks activity a chosen red flag needs; adding it makes a new version."""

    segment_id: str
    flag_id: str
    #: Activity kinds the segment's normal would gain (codes and ``FOREIGN``).
    missing: tuple[str, ...]
    #: The question, in plain words.
    message: str


class NeedsWidening(AppError):
    """The run can't start until the user answers each offer: Yes (``widen_segment``) or No (``left_out``)."""

    def __init__(self, offers: Sequence[WideningOffer]) -> None:
        self.offers = list(offers)
        super().__init__(" ".join(o.message for o in self.offers))


@dataclass(frozen=True)
class Preview:
    """One sample customer from a template, generated in-process (no model calls)."""

    #: Plain lines: who they are and their facts, with setting labels.
    summary: list[str]
    #: The last month's transactions: date, activity, direction (in/out), amount.
    month: list[dict[str, Any]]
    #: ``(YYYY-MM, total value of that month's transactions)`` for the twelve months.
    year: list[tuple[str, float]]


def _and(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _kind_words(kinds: Sequence[str], joiner: str) -> str:
    words = [fit.KIND_WORDS[k] for k in _KIND_ORDER if k in set(kinds)]
    return _and(words) if joiner == "and" else words[0] if len(words) == 1 else \
        f"{', '.join(words[:-1])} or {words[-1]}"


def _ref(t: SegmentTemplate) -> tuple[str, int, str]:
    return (t.segment_id, t.version, t.sha256())


def _fact_text(key: str, value: Any) -> str:
    setting = SETTINGS[key]
    if isinstance(value, tuple | list):
        return ", ".join(str(v).replace("_", " ") for v in value)
    if isinstance(value, str):
        return value.replace("_", " ")
    if key in SHARE_KEYS:
        return f"{float(value):.0%}"
    if setting.unit == "$":
        return f"${float(value):,.0f}"
    number = f"{float(value):g}"
    return f"{number} {setting.unit}".strip()


class SegmentsMixin:
    """Segment operations of ``Service`` (see the module docstring)."""

    paths: AppPaths
    store: Store

    if TYPE_CHECKING:  # provided by Service
        def _require(self, session: Session | None) -> None: ...
        def _audit(self, card_id: str, event: str, version: int, record: dict[str, Any]) -> None: ...
        def card(self, card_id: str) -> Card: ...
        def _row(self, card_id: str) -> dict[str, Any]: ...
        def _author(self) -> AuthorBackend: ...
        @staticmethod
        def _usage(author: AuthorBackend) -> dict[str, int] | None: ...

    # ------------------------------------------------------------------ the institution's kind and lines (R83)
    def institution_about(self) -> dict[str, Any]:
        """The institution's kind and main lines of business. Kept outside ``Profile``, so it never
        changes generated activity (R83)."""
        return self.store.setting("institution_about", {"revision": 0, "kind": None, "lines": []})

    def save_institution_about(self, session: Session | None, kind: str, lines: Sequence[str]) -> int:
        """Save the kind and lines as the next revision (audited). Returns the revision."""
        self._require(session)
        if kind not in ABOUT_KINDS:
            raise AppError("Choose the kind of institution: community, regional or large.")
        kept = [" ".join(str(line).split()) for line in lines or ()]
        kept = [line for line in kept if line]
        if len(kept) > MAX_ABOUT_LINES or any(len(line) > MAX_ABOUT_CHARS for line in kept):
            raise AppError(f"Name at most {MAX_ABOUT_LINES} lines of business, each in a few words.")
        revision = int(self.institution_about().get("revision", 0)) + 1
        about = {"revision": revision, "kind": kind, "lines": kept}
        self.store.set_setting("institution_about", about)
        self._audit("institution", "institution_about_saved", revision, {**about, "by": getpass.getuser()})
        return revision

    # ------------------------------------------------------------------ templates
    def ensure_builtin_segments(self) -> None:
        """Add the built-in templates as drafts, version 1, the first time the app starts (R94a).

        A built-in whose only row is still that version-1 draft was never approved or redrafted,
        so it is refreshed to the current built-in (for example after the industry vocabulary
        changed); any other history is left as it is.
        """
        for t in BUILTIN.values():
            self.store.run(
                "UPDATE segments SET name = ?, template = ?, sha256 = ? "
                "WHERE segment_id = ? AND version = 1 AND state = 'draft' AND sha256 != ? "
                "AND (SELECT COUNT(*) FROM segments WHERE segment_id = ?) = 1",
                t.name, json.dumps(t.to_dict()), t.sha256(), t.segment_id, t.sha256(), t.segment_id)
            self.store.run(
                "INSERT OR IGNORE INTO segments(segment_id, version, name, template, sha256, state, created) "
                "SELECT ?, ?, ?, ?, ?, 'draft', ? WHERE NOT EXISTS (SELECT 1 FROM segments WHERE segment_id = ?)",
                t.segment_id, t.version, t.name, json.dumps(t.to_dict()), t.sha256(), now(), t.segment_id)

    def _segment_rows(self, segment_id: str) -> list[dict[str, Any]]:
        return self.store.all("SELECT * FROM segments WHERE segment_id = ? ORDER BY version", segment_id)

    @staticmethod
    def _template(row: dict[str, Any]) -> SegmentTemplate:
        return SegmentTemplate.from_dict(json.loads(row["template"]))

    def segments(self) -> list[dict[str, Any]]:
        """One entry per segment: its latest version and state, and the version runs use now."""
        by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self.store.all("SELECT * FROM segments ORDER BY segment_id, version"):
            by_id[row["segment_id"]].append(row)
        out = []
        for segment_id, rows in by_id.items():
            latest = rows[-1]
            approved = [r["version"] for r in rows if r["state"] == "approved"]
            out.append({
                "segment_id": segment_id, "name": latest["name"], "version": latest["version"],
                "state": latest["state"], "approved_version": approved[-1] if approved else None,
                "versions": [{"version": r["version"], "state": r["state"]} for r in rows],
                "job": self._active_draft_job(segment_id),
            })
        return out

    def segment(self, segment_id: str, version: int | None = None) -> SegmentTemplate:
        """A template version (the latest when ``version`` is None)."""
        if version is None:
            row = self.store.one("SELECT * FROM segments WHERE segment_id = ? ORDER BY version DESC LIMIT 1",
                                 segment_id)
        else:
            row = self.store.one("SELECT * FROM segments WHERE segment_id = ? AND version = ?", segment_id,
                                 int(version))
        if row is None:
            raise AppError(f"There is no customer segment {segment_id!r}"
                           + (f" version {version}." if version is not None else "."))
        return self._template(row)

    def approved_segments(self) -> list[SegmentTemplate]:
        """The version of each segment that runs use now (one per segment, by id)."""
        return [self._template(r) for r in self.store.all(
            "SELECT * FROM segments WHERE state = 'approved' ORDER BY segment_id")]

    def save_draft(self, session: Session | None, template: SegmentTemplate) -> int:
        """Save ``template`` as the segment's next version, a draft. Returns the new version."""
        self._require(session)
        return self._store_draft(template, {})

    def _store_draft(self, template: SegmentTemplate, record: dict[str, Any], *,
                     about_revision: int | None = None) -> int:
        """Save ``template`` as the next version. ``about_revision``: the "about" revision the author was
        given (a draft job's snapshot); else today's."""
        if not SEGMENT_ID.fullmatch(template.segment_id):
            raise AppError("A segment id is 2 to 48 lower-case letters, digits or underscores, starting with a "
                           "letter.")
        problems = validate_template(template, active_profile(self.paths))
        if problems:
            raise AppError("This segment can't be saved: " + "; ".join(problems) + ".")
        rows = self._segment_rows(template.segment_id)
        if rows and rows[-1]["sha256"] == template.sha256():
            raise NotAllowed("Nothing changed since the last version of this segment.")
        version = rows[-1]["version"] + 1 if rows else 1
        new = replace(template, version=version)
        about = int(self.institution_about().get("revision", 0)) if about_revision is None else int(about_revision)
        self.store.run(
            "INSERT INTO segments(segment_id, version, name, template, sha256, state, created, about_revision) "
            "VALUES (?, ?, ?, ?, ?, 'draft', ?, ?)",
            new.segment_id, version, new.name, json.dumps(new.to_dict()), new.sha256(), now(), about)
        self._audit(f"segment:{new.segment_id}", "segment_saved", version,
                    {**record, "sha256": new.sha256(), "about_revision": about, "by": getpass.getuser()})
        return version

    def adjust_segment(self, session: Session | None, segment_id: str, key: str, value: Any) -> int:
        """Change one setting of the latest version; saved as a new draft version. Returns it."""
        self._require(session)
        template = self.segment(segment_id)
        setting = SETTINGS.get(key)
        if setting is None or template.customer_type not in setting.customer_types:
            raise AppError("There is no setting like that for this segment.")
        parsed = self._setting_value(setting.label, setting.kind, value)
        settings = dict(template.settings)
        settings[key] = parsed
        try:
            adjusted = replace(template, settings=settings)
        except TemplateError as exc:
            raise AppError(f"{setting.label}: {exc}") from None
        written = {"low": parsed.low, "high": parsed.high} if isinstance(parsed, Range) else list(parsed)
        return self._store_draft(adjusted, {"adjusted": key, "value": written, "from_version": template.version})

    @staticmethod
    def _setting_value(label: str, kind: str, value: Any) -> Range | tuple[str, ...]:
        if kind == "range":
            if isinstance(value, Range):
                return value
            if isinstance(value, Mapping):
                value = (value.get("low"), value.get("high"))
            if (isinstance(value, Sequence) and not isinstance(value, str) and len(value) == 2
                    and all(isinstance(v, int | float) and not isinstance(v, bool) for v in value)):
                return Range(float(value[0]), float(value[1]))
            raise AppError(f"{label} needs a low and a high number.")
        if isinstance(value, str) or not isinstance(value, Sequence) or not all(isinstance(v, str) for v in value):
            raise AppError(f"{label} needs a list of values.")
        return tuple(value)

    def approve_segment(self, session: Session | None, segment_id: str) -> int:
        """The human approval of the latest version (R88). Retires earlier approved versions and
        queues a check over every approved detector and template (R96). Returns the version.

        A latest version that ``needs_review`` (an institution change broke it, R96a) can be
        approved again once it is valid under today's institution, e.g. after the change was undone."""
        self._require(session)
        rows = self._segment_rows(segment_id)
        if not rows:
            raise AppError(f"There is no customer segment {segment_id!r}.")
        latest = rows[-1]
        template = self._template(latest)
        institution = active_profile(self.paths)
        problems = validate_template(template, institution)
        if latest["state"] == "approved":
            raise NotAllowed(f"{template.name} version {template.version} is already approved.")
        if latest["state"] == "needs_review" and problems:
            raise NotAllowed(f"{template.name} needs review: {'; '.join(problems)}. "
                             "Adjust it to make a new version, then approve that.")
        note = ("approved again: it needed review after an institution change and fits today's institution"
                if latest["state"] == "needs_review" else None)
        if latest["state"] not in ("draft", "needs_review"):
            raise NotAllowed(f"Only the latest draft of {template.name} can be approved.")
        if problems:
            raise NotAllowed("Not ready to approve: " + "; ".join(problems) + ".")
        stamp, who = now(), getpass.getuser()
        with self.store.connect() as con:
            con.execute("UPDATE segments SET state = 'retired' WHERE segment_id = ? AND version < ? "
                        "AND state IN ('approved', 'needs_review')", (segment_id, template.version))
            con.execute("UPDATE segments SET state = 'approved', approved_by = ?, approved_at = ? "
                        "WHERE segment_id = ? AND version = ?", (who, stamp, segment_id, template.version))
        self._audit(f"segment:{segment_id}", "segment_approved", template.version, {
            "sha256": template.sha256(), "template": template.to_dict(), "approved_by": who, "approved_at": stamp,
            "institution": {"version": institution.version, "sha256": institution.sha256()},
            **({"note": note} if note else {}),
        })
        self.queue_segment_checks()
        return template.version

    def _institution_changed_segments(self, profile: Profile) -> None:
        """After an institution save: flag approved templates it breaks (R96a), check the rest."""
        for template in self.approved_segments():
            problems = validate_template(template, profile)
            if not problems:
                continue
            self.store.run("UPDATE segments SET state = 'needs_review' WHERE segment_id = ? AND version = ?",
                           template.segment_id, template.version)
            self._audit(f"segment:{template.segment_id}", "segment_needs_review", template.version,
                        {"problems": problems, "institution_version": profile.version})
        self.queue_segment_checks()

    # ------------------------------------------------------------------ checks (R96)
    def _active_draft_job(self, segment_id: str) -> dict[str, Any] | None:
        for job in self.store.all("SELECT * FROM jobs WHERE kind = 'segment_draft' AND state IN ('queued', 'running') "
                                  "ORDER BY id"):
            if json.loads(job["payload"]).get("segment_id") == segment_id:
                return job
        return None

    def _approved_cards(self) -> list[ApprovedCard]:
        from redflag_sim.app.service import list_approved_cards

        return list_approved_cards(self.paths)

    @staticmethod
    def _key(detectors: Sequence[Sequence[Any]], templates: Sequence[SegmentTemplate],
             institution: Sequence[Any]) -> str:
        """The check key of every approved detector, every approved template and the institution.

        ``detectors``: ``(flag_id, version, detector sha)``; ``institution``: ``(version, sha)``.
        """
        from redflag_sim.segments.checks import check_key

        return check_key([tuple(d) for d in detectors], [_ref(t) for t in templates], int(institution[0]),
                         str(institution[1]))

    @staticmethod
    def _detector_refs(cards: Sequence[ApprovedCard]) -> list[list[Any]]:
        return [[c.card_id, c.version, c.detector_sha256] for c in cards]

    def _current_check(self) -> tuple[str, dict[str, Any], list[ApprovedCard]]:
        """The key of today's all-approved combination, what it names, and the approved cards."""
        cards = self._approved_cards()
        institution = active_profile(self.paths)
        templates = self.approved_segments()
        what = {
            "detectors": self._detector_refs(cards),
            "templates": [list(_ref(t)) for t in sorted(templates, key=lambda t: t.segment_id)],
            "institution": [institution.version, institution.sha256()],
        }
        return self._key(what["detectors"], templates, what["institution"]), what, cards

    def _check_row(self, key: str) -> dict[str, Any] | None:
        row = self.store.one("SELECT * FROM segment_checks WHERE check_key = ?", key)
        if row is not None:
            row["detail"] = json.loads(row["detail"])
        return row

    def _write_check(self, key: str, result: str, detail: dict[str, Any]) -> None:
        self.store.run(
            "INSERT INTO segment_checks(check_key, flag_id, segment_id, segment_version, result, detail, created) "
            "VALUES (?, NULL, NULL, NULL, ?, ?, ?) ON CONFLICT(check_key) DO UPDATE SET result = excluded.result, "
            "detail = excluded.detail, created = excluded.created",
            key, result, json.dumps(detail), now())

    def queue_segment_checks(self) -> int | None:
        """Queue one ``segment_check`` over every approved detector and every approved template (each
        alone and all mixed, R96). Returns the job id, or None when that combination is settled."""
        if not self.approved_segments():
            return None
        key, what, cards = self._current_check()
        if (self._check_row(key) or {}).get("result") in FINAL:
            return None
        if not cards:  # nothing to check: no approved detector can fire on these customers
            self._write_check(key, "passed", {**what, "clashes": []})
            return None
        job_id = jobs.submit(self.store, "segment_check", payload=what)
        self._write_check(key, "pending", {**what, "job": job_id})
        return job_id

    def run_segment_check_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        """The worker's side: run ``check_segments`` over the combination the job names and settle its key."""
        from redflag_sim.segments import checks
        from redflag_sim.stage_b.accept import ApprovedDetector
        from redflag_sim.stage_b.ground_truth import plain_name

        payload = job["payload"]
        what = {k: payload[k] for k in ("detectors", "templates", "institution")}
        templates = [self._pinned_template(*ref) for ref in payload["templates"]]
        key = self._key(payload["detectors"], templates, payload["institution"])
        current = {c.card_id: c for c in self._approved_cards()}
        cards, changed = [], []
        for flag_id, version, sha in payload["detectors"]:
            card = current.get(flag_id)
            if card is None or (card.version, card.detector_sha256) != (version, sha):
                changed.append(flag_id)
            else:
                cards.append(card)
        institution = active_profile(self.paths)
        try:
            if changed:
                raise AppError(f"{', '.join(map(plain_name, changed))} changed after this check was requested; "
                               "a newer check covers it.")
            if [institution.version, institution.sha256()] != payload["institution"]:
                raise AppError("The institution's settings changed after this check was requested.")
            jobs.progress(self.store, job["id"], "Checking the approved red flags against ordinary customers")
            clashes = checks.check_segments([ApprovedDetector.from_approved(c) for c in cards], templates,
                                            institution, self.paths.runs / f"segment_check_job{job['id']}")
        except Exception as exc:
            row = self._check_row(key)
            if row is not None and row["result"] == "pending" and row["detail"].get("job") == job["id"]:
                self._write_check(key, "failed", {**what, "job": job["id"], "error": f"{type(exc).__name__}: {exc}"})
            raise
        if (self._check_row(key) or {}).get("result") not in FINAL:  # settled before: earlier results stay
            self._write_check(key, "clashes" if clashes else "passed", {
                **what, "job": job["id"],
                "clashes": [{"flag_id": c.flag_id, "segment_ids": list(c.segment_ids), "kind": c.kind,
                             "phase": c.phase, "example": c.example} for c in clashes],
            })
        return None, ""

    @staticmethod
    def _plain_example(clash: Mapping[str, Any]) -> str:
        from redflag_sim.stage_b.ground_truth import plain_name

        return str(clash["example"]).replace(clash["flag_id"], plain_name(clash["flag_id"]))

    def _clashes_naming(self, row: dict[str, Any], segment_ids: Sequence[str],
                        flag_ids: Sequence[str] | None = None, *, selected: Sequence[str] | None = None,
                        left_out: Mapping[str, Sequence[str]] | None = None,
                        templates: Sequence[SegmentTemplate] = ()) -> list[str]:
        """Plain examples of the row's clashes whose population includes any of ``segment_ids``.

        ``selected``: the run's red flags. A population clash always counts. A replay clash then
        counts only where the allocator could plant its card: a selected card, in a chosen segment
        it fits (``templates``: the chosen segments' templates) and was not left out of
        (``left_out``: the run's "No" answers). A clash with no recorded phase is a population clash.
        """
        chosen, wanted = set(segment_ids), set(flag_ids or ())
        by_id = {t.segment_id: t for t in templates}
        out: list[str] = []
        for clash in row["detail"].get("clashes", []):
            replay = clash.get("phase") == REPLAY_PHASE
            if replay and selected is not None and not self._plantable(clash, selected, chosen, by_id, left_out):
                continue
            if set(clash["segment_ids"]) & chosen and (not wanted or clash["flag_id"] in wanted):
                example = self._plain_example(clash)
                if example not in out:
                    out.append(example)
        return out

    def _plantable(self, clash: Mapping[str, Any], selected: Sequence[str], chosen: set[str],
                   templates: Mapping[str, SegmentTemplate], left_out: Mapping[str, Sequence[str]] | None) -> bool:
        """Whether the run could plant the clash's card in one of the clash's segments."""
        flag = clash["flag_id"]
        if flag not in selected:
            return False
        out = set((left_out or {}).get(flag, ()))
        card = None
        for segment_id in clash["segment_ids"]:
            if segment_id not in chosen or segment_id in out:
                continue
            template = templates.get(segment_id)
            if template is None:
                return True  # nothing to judge fit by: count it
            card = card or self.card(flag)
            if not fit.fits(card, template):
                return True
        return False

    def segment_clashes(self, flag_ids: Sequence[str] | None, segment_ids: Sequence[str]) -> list[str]:
        """Plain clash examples for these red flags (all, when None or empty) that involve any of these
        segments, from the settled check of today's approved detectors, templates and institution."""
        key, _, _ = self._current_check()
        row = self._check_row(key)
        if row is None or row["result"] not in FINAL:
            return []
        return self._clashes_naming(row, segment_ids, flag_ids)

    def segment_check_state(self) -> str:
        """The state of the check of today's approved detectors, templates and institution (R96):
        ``none`` (never queued), ``pending``, ``passed``, ``clashes`` or ``failed``. A pending check
        whose job is no longer queued or running counts as failed, as in the run gate."""
        key, _, cards = self._current_check()
        if not cards:
            return "passed"  # no approved detector can fire on these customers
        row = self._check_row(key)
        if row is None:
            return "none"
        if row["result"] == "pending":
            job = jobs.get(self.store, row["detail"].get("job", 0))
            return "pending" if job is not None and job["state"] in jobs.ACTIVE else "failed"
        return str(row["result"])

    # ------------------------------------------------------------------ widening (R92a)
    def _missing_kinds(self, card: Card, template: SegmentTemplate, institution: Profile) -> tuple[str, ...]:
        """Kinds ``template`` would need for ``card`` to fit, among those its settings can make at this
        institution; empty when it fits or can't be widened to fit (``fit.missing_kinds``)."""
        return fit.missing_kinds(card, template, institution)

    def _offer(self, flag_id: str, template: SegmentTemplate, missing: Sequence[str]) -> WideningOffer:
        from redflag_sim.stage_b.ground_truth import plain_name

        labels = [s.label for s in SETTINGS.values()
                  if template.customer_type in s.customer_types and s.kinds & set(missing)]
        message = (f"{template.name} customers have no {_kind_words(missing, 'or')} in their normal activity, "
                   f"which {plain_name(flag_id)} needs. Add rare, ordinary {_kind_words(missing, 'and')} to "
                   f"their normal ({_and(labels)})?")
        return WideningOffer(template.segment_id, flag_id, tuple(missing), message)

    def widen_segment(self, session: Session | None, segment_id: str, flag_id: str) -> int:
        """Yes to a widening offer: queue a ``segment_draft`` job that redrafts the approved version
        with the missing activity kinds. Its result is a new draft version for review and approval.
        Returns the job id."""
        self._require(session)
        template = next((t for t in self.approved_segments() if t.segment_id == segment_id), None)
        if template is None:
            raise NotAllowed("Only an approved segment can be widened.")
        latest = self._segment_rows(segment_id)[-1]
        if latest["version"] > template.version and latest["state"] == "draft":
            # Widening redrafts the approved version; a waiting newer draft would be left behind.
            raise NotAllowed(f"Version {latest['version']} of {latest['name']} is a newer draft that isn't "
                             f"approved yet. Approve version {latest['version']} of {latest['name']} first, "
                             "then widen it.")
        card = self.card(flag_id)
        from redflag_sim.stage_b.ground_truth import plain_name

        if not fit.fits(card, template):
            raise AppError(f"{template.name} already has the activity {plain_name(flag_id)} needs.")
        missing = self._missing_kinds(card, template, active_profile(self.paths))
        if not missing:
            raise AppError(f"{template.name} can't gain the activity {plain_name(flag_id)} needs at this "
                           "institution.")
        if self._active_draft_job(segment_id):
            raise NotAllowed(f"A new version of {template.name} is already being drafted.")
        payload = {  # activity kinds only: the author never sees the card (R86)
            "segment_id": segment_id, "base_version": template.version,
            "planned_kinds": sorted(template.planned_kinds | set(missing)), "added_kinds": list(missing),
            "about_revision": int(self.institution_about().get("revision", 0)),
        }
        job_id = jobs.submit(self.store, "segment_draft", payload=payload)
        self._remember_planned_cards(job_id, [flag_id])
        self._audit(f"segment:{segment_id}", "segment_widening_requested", template.version,
                    {"flag_id": flag_id, "added_kinds": list(missing), "job": job_id, "by": getpass.getuser()})
        return job_id

    # ------------------------------------------------------------------ the segment author (R84–R86, R92)
    def suggest_segments(self, session: Session | None) -> int:
        """Ask the author for 3–8 segments typical of this institution (R84). Returns the job id."""
        self._require(session)
        about = self.institution_about()
        if about.get("kind") not in ABOUT_KINDS:
            raise AppError("Save the kind of institution and its lines of business first.")
        active = self.store.one("SELECT id FROM jobs WHERE kind = 'segment_suggest' AND state IN ('queued', "
                                "'running') ORDER BY id LIMIT 1")
        if active is not None:
            return int(active["id"])
        return jobs.submit(self.store, "segment_suggest", payload={"about_revision": int(about["revision"])})

    def segment_suggestions(self) -> dict[str, Any] | None:
        """The latest suggestions: ``{"about_revision", "items": [{name, description, expressible, reason,
        coming_later}]}``; an item with ``coming_later`` is shown with its reason, never drafted (R85)."""
        return self.store.setting("segment_suggestions")

    def run_segment_suggest_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        from redflag_sim.segments.author import SegmentAuthorError, suggest_segments

        about, author = self.institution_about(), self._author()
        jobs.progress(self.store, job["id"], "Suggesting customer segments")
        try:
            items = suggest_segments(about, active_profile(self.paths), author,
                                     self.paths.runs / f"segment_suggest_{job['id']}")
        except SegmentAuthorError as exc:
            raise AppError(f"The AI could not suggest segments: {exc}.") from None
        self.store.set_setting("segment_suggestions", {
            "about_revision": int(about.get("revision", 0)), "job": job["id"], "items": [s.to_dict() for s in items],
        })
        return self._usage(author), getattr(author, "label", "")

    def _new_segment_id(self, name: str) -> str:
        from redflag_sim.segments.author import segment_id_for

        taken = {r["segment_id"] for r in self.store.all("SELECT DISTINCT segment_id FROM segments")}
        taken |= {json.loads(j["payload"]).get("segment_id") for j in self.store.all(
            "SELECT payload FROM jobs WHERE kind = 'segment_draft' AND state IN ('queued', 'running')")}
        base = segment_id_for(name)
        candidate, n = base, 2
        while candidate in taken:
            suffix = f"_{n}"
            candidate, n = base[:48 - len(suffix)] + suffix, n + 1
        return candidate

    def draft_segment(self, session: Session | None, name: str, description: str,
                      planned_card_ids: Sequence[str]) -> int:
        """Queue a draft of a new segment (R86). ``planned_card_ids`` may name any card in the app, approved
        or not (R92); code turns each card's current version into activity kinds, and only those kinds
        reach the author (R86). Returns the job id."""
        self._require(session)
        name, description = " ".join(str(name or "").split()), " ".join(str(description or "").split())
        if not name or len(name) > MAX_SEGMENT_NAME:
            raise AppError(f"Name the segment in a few words (at most {MAX_SEGMENT_NAME} characters).")
        if len(description) > MAX_SEGMENT_DESCRIPTION:
            raise AppError(f"Describe the segment in a sentence or two (at most {MAX_SEGMENT_DESCRIPTION} "
                           "characters).")
        planned = list(dict.fromkeys(planned_card_ids or ()))
        kinds: set[str] = set()
        for card_id in planned:
            self._row(card_id)  # any card in the app, approved or not
            kinds |= fit.activity_kinds(self.card(card_id))
        segment_id = self._new_segment_id(name)
        payload = {  # activity kinds only: no card id or name, and the author never sees the cards (R86)
            "segment_id": segment_id, "name": name, "description": description, "planned_kinds": sorted(kinds),
            "about_revision": int(self.institution_about().get("revision", 0)),
        }
        job_id = jobs.submit(self.store, "segment_draft", payload=payload)
        warnings = self._remember_planned_cards(job_id, planned)
        self._audit(f"segment:{segment_id}", "segment_draft_requested", 0, {
            "name": name, "planned_card_ids": planned, "planned_kinds": sorted(kinds), "warnings": warnings,
            "job": job_id, "by": getpass.getuser()})
        return job_id

    def _unmakeable_warnings(self, card_ids: Sequence[str], institution: Profile) -> list[str]:
        """Plain lines for planned red flags needing activity no segment setting can make here."""
        from redflag_sim.stage_b.ground_truth import plain_name

        anywhere = fit.makeable_kinds("individual", institution) | fit.makeable_kinds("business", institution)
        lines = []
        for card_id in card_ids:
            if not (self.paths.card_dir(card_id) / "card.yaml").is_file():
                continue
            missing = fit.activity_kinds(self.card(card_id)) - anywhere
            if missing:
                lines.append(f"{plain_name(card_id)} needs {_kind_words(sorted(missing), 'and')}, which no "
                             "segment setting can make at this institution.")
        return lines

    def draft_warnings(self, job_id: int) -> list[str]:
        """Up-front warnings for a queued draft (R89): planned red flags it can't hold at this institution."""
        entry = (self.store.setting("segment_planned_cards") or {}).get(str(job_id)) or {}
        return list(entry.get("warnings", []))

    def _remember_planned_cards(self, job_id: int, card_ids: Sequence[str]) -> list[str]:
        """Keep a draft job's planned cards and up-front warnings outside its payload (only code reads them,
        for the fit check after drafting; the author gets activity kinds only, R86). Returns the warnings."""
        warnings = self._unmakeable_warnings(card_ids, active_profile(self.paths))
        planned = dict(self.store.setting("segment_planned_cards") or {})
        planned[str(job_id)] = {"cards": list(card_ids), "warnings": warnings}
        self.store.set_setting("segment_planned_cards", planned)
        return warnings

    def _planned_fit_lines(self, template: SegmentTemplate, card_ids: Sequence[str],
                           institution: Profile) -> list[str]:
        """Plain lines for each planned red flag the drafted template doesn't fit, with the reason."""
        from redflag_sim.stage_b.ground_truth import plain_name

        makeable = fit.makeable_kinds(template.customer_type, institution)
        lines: list[str] = []
        for card_id in card_ids:
            if not (self.paths.card_dir(card_id) / "card.yaml").is_file():
                continue  # deleted meanwhile: nothing to check
            card = self.card(card_id)
            for condition, kinds in zip(card.conditions, fit.condition_kinds(card), strict=True):
                if fit.condition_met(card, template, condition.id):
                    continue
                offered = {k for k in kinds if k == fit.FOREIGN or k in institution.offered}
                if not offered:
                    reason = f"{_kind_words(sorted(kinds), 'or')} aren't offered here"
                elif not kinds & makeable:
                    reason = (f"no setting for {template.customer_type} customers makes "
                              f"{_kind_words(sorted(offered), 'or')}")
                else:
                    reason = f"its customers have no {_kind_words(sorted(kinds), 'or')} in their normal activity"
                line = f"{plain_name(card_id)} won't fit {template.name}: {reason}."
                if line not in lines:
                    lines.append(line)
        return lines

    def segment_draft_notes(self, segment_id: str, version: int | None = None) -> dict[str, Any]:
        """What code noticed about a drafted version: ``dropped_kinds``, ``changed`` / ``forced`` (setting
        labels), ``planned_fit`` (plain lines) and ``planned_card_ids``; empty for a version not drafted
        by the author."""
        if version is None:
            version = self.segment(segment_id).version
        return ((self.store.setting("segment_draft_notes") or {}).get(segment_id) or {}).get(str(version), {})

    def segment_planned_fit(self, segment_id: str, version: int | None = None) -> list[str]:
        """Plain lines for the review page: planned red flags this version won't fit, and why (R89, R92)."""
        return list(self.segment_draft_notes(segment_id, version).get("planned_fit", []))

    def run_segment_draft_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        """The worker's side: draft (or redraft from ``base_version``) with the segment author and save the
        result as the segment's next draft version, recording the "about" revision (R83, R86)."""
        from redflag_sim.segments.author import (
            NotExpressible,
            SegmentAuthorError,
            draft,
        )

        payload = job["payload"]
        institution = active_profile(self.paths)
        planned_cards = ((self.store.setting("segment_planned_cards") or {}).get(str(job["id"])) or {}).get(
            "cards", [])
        base = None
        if payload.get("base_version") is not None:
            base = self.segment(payload["segment_id"], int(payload["base_version"]))
            name, description = base.name, base.description
        else:
            name, description = payload["name"], payload.get("description", "")
        answers = {str(k): str(v) for k, v in (payload.get("answers") or {}).items()}
        author = self._author()
        jobs.progress(self.store, job["id"], f"Drafting {name}")
        added = payload.get("added_kinds")
        about = self.institution_about()  # one snapshot: what the author is given is what the version records
        try:
            result = draft(
                name, description, about, institution,
                frozenset(payload.get("planned_kinds") or ()), author,
                self.paths.runs / f"segment_draft_{job['id']}", answers=answers, base=base,
                segment_id=payload["segment_id"], added_kinds=frozenset(added) if added is not None else None)
        except NotExpressible as exc:
            raise AppError(f"{name} can't be described with the settings yet (coming later): {exc}.") from None
        except SegmentAuthorError as exc:
            raise AppError(f"The AI could not draft a valid segment: {exc}.") from None
        template = result.template
        notes = {
            "planned_card_ids": list(planned_cards),
            "dropped_kinds": sorted(result.dropped_kinds),
            "changed": [SETTINGS[k].label for k in result.changed],
            "forced": [SETTINGS[k].label for k in result.forced],
            "planned_fit": [*self._unmakeable_warnings(planned_cards, institution),
                            *self._planned_fit_lines(template, planned_cards, institution)],
        }
        version = self._store_draft(template, {
            "job": job["id"], "drafted_by": getattr(author, "label", ""),
            "planned_kinds": sorted(template.planned_kinds),
            "from_version": base.version if base is not None else None, "answers": answers,
            **{k: v for k, v in notes.items() if k != "planned_card_ids"},
            "changed_keys": list(result.changed), "forced_keys": list(result.forced),
        }, about_revision=int(about.get("revision", 0)))
        stored = dict(self.store.setting("segment_draft_notes") or {})
        stored.setdefault(template.segment_id, {})[str(version)] = notes
        self.store.set_setting("segment_draft_notes", stored)
        return self._usage(author), getattr(author, "label", "")

    def ask_more(self, session: Session | None, segment_id: str) -> int:
        """"Ask me more" (R86): queue a round of questions about the latest version. Returns the job id."""
        self._require(session)
        template = self.segment(segment_id)
        if self._active_draft_job(segment_id):
            raise NotAllowed(f"A new version of {template.name} is being drafted. Wait for it first.")
        return jobs.submit(self.store, "segment_questions",
                           payload={"segment_id": segment_id, "version": template.version})

    def segment_questions(self, segment_id: str) -> list[dict[str, str]]:
        """The open questions about the latest version (``[{setting, text}]``); empty when none."""
        asked = (self.store.setting("segment_questions") or {}).get(segment_id)
        rows = self._segment_rows(segment_id)
        if not asked or not rows or asked["version"] != rows[-1]["version"]:
            return []
        return list(asked["questions"])

    def run_segment_questions_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        from redflag_sim.segments.author import SegmentAuthorError, questions_for

        payload = job["payload"]
        template = self.segment(payload["segment_id"], int(payload["version"]))
        author = self._author()
        jobs.progress(self.store, job["id"], f"Finding questions about {template.name}")
        try:
            questions = questions_for(template, self.institution_about(), author,
                                      self.paths.runs / f"segment_questions_{job['id']}")
        except SegmentAuthorError as exc:
            raise AppError(f"The AI could not write questions: {exc}.") from None
        asked = dict(self.store.setting("segment_questions") or {})
        asked[template.segment_id] = {"version": template.version, "questions": [q.to_dict() for q in questions]}
        self.store.set_setting("segment_questions", asked)
        return self._usage(author), getattr(author, "label", "")

    def answer_questions(self, session: Session | None, segment_id: str, answers: Mapping[str, str]) -> int:
        """The user's answers to "ask me more": queue a redraft of the latest version with them. The result
        is a new draft version. Returns the job id."""
        self._require(session)
        template = self.segment(segment_id)
        asked = {q["setting"] for q in self.segment_questions(segment_id)}
        if not asked:
            raise AppError(f"There are no open questions about {template.name}. Choose Ask me more first.")
        kept = {str(k): " ".join(str(v or "").split()) for k, v in (answers or {}).items()}
        kept = {k: v for k, v in kept.items() if v}
        if not kept:
            raise AppError("Answer at least one question.")
        if set(kept) - asked or any(len(v) > MAX_SEGMENT_DESCRIPTION for v in kept.values()):
            raise AppError(f"Answer only the questions asked, each in at most {MAX_SEGMENT_DESCRIPTION} characters.")
        if self._active_draft_job(segment_id):
            raise NotAllowed(f"A new version of {template.name} is already being drafted.")
        payload = {
            "segment_id": segment_id, "base_version": template.version,
            "planned_kinds": sorted(template.planned_kinds), "answers": kept,
            "about_revision": int(self.institution_about().get("revision", 0)),
        }
        job_id = jobs.submit(self.store, "segment_draft", payload=payload)
        self._remember_planned_cards(job_id, self.segment_draft_notes(segment_id).get("planned_card_ids", []))
        self._audit(f"segment:{segment_id}", "segment_questions_answered", template.version,
                    {"answers": kept, "job": job_id, "by": getpass.getuser()})
        return job_id

    # ------------------------------------------------------------------ the run gate (R94, R96)
    def segment_run_gate(
        self, flag_ids: Sequence[str], segment_ids: Sequence[str] | None,
        left_out: Mapping[str, Sequence[str]] | None = None, *, start_missing: bool = True,
    ) -> tuple[list[SegmentTemplate], dict[str, list[str]]]:
        """The chosen segments' approved templates and the canonical ``left_out``, or a refusal.

        Order: each segment approved; widening offers (``NeedsWidening``); a red flag left in no
        segment; the settled all-approved check (``_require_check``). ``start_missing`` queues the
        all-approved check when it is missing or failed (never a check of a subset).
        """
        from redflag_sim.stage_b.allocate import AllocationError, eligible_segments
        from redflag_sim.stage_b.ground_truth import plain_name
        from redflag_sim.stage_b.pipeline import left_out_record

        ids = list(dict.fromkeys(segment_ids or []))
        if not ids:
            raise AppError("Choose at least one customer segment.")
        templates, problems = [], []
        for segment_id in ids:
            rows = self._segment_rows(segment_id)
            approved = [r for r in rows if r["state"] == "approved"]
            if approved:
                templates.append(self._template(approved[-1]))
            elif not rows:
                problems.append(f"There is no customer segment {segment_id!r}.")
            elif any(r["state"] == "needs_review" for r in rows):
                problems.append(f"{rows[-1]['name']} needs review: the institution's settings changed and it can't "
                                "be met any more. Adjust it, then approve the new version.")
            else:
                problems.append(f"{rows[-1]['name']} isn't approved yet.")
        if problems:
            raise NotAllowed(" ".join(problems))
        names = {t.segment_id: t.name for t in templates}
        for flag, out in (left_out or {}).items():
            if flag not in flag_ids:
                raise AppError(f"{plain_name(flag)} isn't in this run, so it can't be left out of a segment.")
            if any(s not in names for s in out):
                raise AppError("You left a red flag out of a segment that isn't in this run.")
        left = left_out_record(left_out)
        cards = {f: self.card(f) for f in flag_ids}
        institution = active_profile(self.paths)
        offers = []
        for flag, card in cards.items():
            for t in templates:
                if t.segment_id in left.get(flag, ()) or not fit.fits(card, t):
                    continue
                missing = self._missing_kinds(card, t, institution)
                if missing:
                    offers.append(self._offer(flag, t, missing))
        if offers:
            raise NeedsWidening(offers)
        try:
            eligible_segments(list(flag_ids), cards, templates, left)
        except AllocationError as exc:
            raise NotAllowed(str(exc)) from None
        self._require_check(flag_ids, templates, start_missing=start_missing, left_out=left)
        return templates, left

    def _require_check(self, flag_ids: Sequence[str], templates: Sequence[SegmentTemplate], *,
                       start_missing: bool, left_out: Mapping[str, Sequence[str]] | None = None) -> None:
        """The settled all-approved check must hold no clash naming a chosen segment that this run's
        cards would meet (R96): a population clash of any card, a replay clash of a selected one
        unless that card is left out of every segment the clash names."""
        key, _, cards = self._current_check()
        if not cards:
            return
        row = self._check_row(key)
        names = ", ".join(t.name for t in templates)
        if row is not None and row["result"] in FINAL:
            examples = self._clashes_naming(row, [t.segment_id for t in templates], selected=list(flag_ids),
                                            left_out=left_out, templates=templates)
            if examples:
                raise NotAllowed(f"Approved red flags clash with {names}, so the run can't start: "
                                 f"{' '.join(examples)} Adjust the segment, or send the red flag back for review.")
            return
        if row is not None and row["result"] == "pending":
            job = jobs.get(self.store, row["detail"].get("job", 0))
            if job is not None and job["state"] in jobs.ACTIVE:
                raise NotAllowed("The app is still checking the approved customer segments against the approved "
                                 "red flags. Start the run when the check finishes.")
            row = {"result": "failed"}
        what = ("The last check of the approved customer segments against the approved red flags didn't finish."
                if row is not None else
                "The approved customer segments haven't been checked against the approved red flags (every "
                "approved red flag and segment, under the current institution settings) yet.")
        if not start_missing:
            raise NotAllowed(f"{what} Open the app to check them, then run again.")
        self.queue_segment_checks()
        raise NotAllowed(f"{what} The app is still checking them now; start the run when the check finishes.")

    def _pinned_template(self, segment_id: str, version: int, sha256: str) -> SegmentTemplate:
        row = self.store.one("SELECT * FROM segments WHERE segment_id = ? AND version = ?", segment_id, int(version))
        if row is None:
            raise AppError(f"Customer segment {segment_id} version {version} is no longer in the app.")
        template = self._template(row)
        if row["sha256"] != sha256 or template.sha256() != sha256:
            raise AppError(f"{template.name} version {version} changed since it was pinned; start a new run "
                           "instead.")
        return template

    def pinned_segments(self, refs: Sequence[SegmentRef]) -> list[SegmentTemplate]:
        """Exactly the versions a run pinned, whatever their state now (R88)."""
        return [self._pinned_template(r.segment_id, r.version, r.sha256) for r in refs]

    # ------------------------------------------------------------------ preview
    def segment_preview(self, segment_id: str, *, seed: int = 1) -> Preview:
        """A sample customer from the latest version, made in-process by code (no model calls)."""
        from redflag_sim.segments.truth import TrueProfileError, draw_true_profile
        from redflag_sim.world.core import World, WorldInvariantError

        template = self.segment(segment_id)
        world = World(seed=seed, institution=active_profile(self.paths))
        start, end = PREVIEW_PERIOD
        try:
            profile = draw_true_profile(world, template, f"preview/{segment_id}")
            world.add_profiled_customer(profile, history_start=start, end=end)
            ledger = world.build()
        except (TrueProfileError, WorldInvariantError) as exc:
            raise AppError(f"A sample customer couldn't be made from this segment: {exc}") from None
        who = "business" if template.customer_type == "business" else "customer"
        summary = [f"{template.name}: {template.description}", f"A sample {who}: {profile.industry}."]
        summary += [f"{SETTINGS[k].label}: {_fact_text(k, profile.facts[k])}" for k in SETTINGS if k in profile.facts]
        months: dict[str, float] = {f"{start.year}-{m:02d}": 0.0 for m in range(1, 13)}
        for txn in ledger:
            month = txn.ts.strftime("%Y-%m")
            if month in months:
                months[month] = round(months[month] + float(txn.amount), 2)
        last = f"{end.year}-{end.month:02d}"
        month_rows = [{"date": t.ts.date().isoformat(), "activity": fit.KIND_WORDS.get(t.code, t.code),
                       "direction": "in" if t.direction == "credit" else "out", "amount": float(t.amount)}
                      for t in ledger if t.ts.strftime("%Y-%m") == last]
        return Preview(summary=summary, month=month_rows, year=list(months.items()))
