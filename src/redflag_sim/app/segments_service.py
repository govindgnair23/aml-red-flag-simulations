"""Customer segments in the app: store, approve, check and the run gate (R83, R88, R92a, R94, R96).

``SegmentsMixin`` is part of ``Service`` (kept in its own module so ``service.py`` stays
readable); it uses the service's store, session check and audit trail.

- **Versions.** Each saved template is a frozen row ``(segment_id, version)`` in ``segments``
  with state ``draft``, ``approved``, ``needs_review`` (an institution change broke it, R96a) or
  ``retired`` (a newer version was approved). Saving or adjusting always makes a new draft
  version; approving the latest draft retires earlier approved versions. Runs pin versions and
  load exactly those on resume, whatever their state now (R88).
- **Checks (R96).** Approving a card or a template, or saving the institution, queues one
  ``segment_check`` job over every approved detector (``list_approved_cards``) and every
  approved template. ``check_segments`` runs each template alone and all of them mixed, so one
  job settles the check key of each template alone and of the whole mix. ``segment_checks``
  holds **one row per check key**: ``result`` is ``pending``, ``passed``, ``clashes`` or
  ``failed``; ``detail`` (JSON) holds the job, what was checked and the clashes. A row's
  ``segment_id`` / ``segment_version`` are set for a template alone and empty for a mix;
  ``flag_id`` is empty (a check covers every approved card; the clashes name theirs). A final
  row (``passed`` / ``clashes``) is never overwritten: earlier checked combinations stay usable.
- **Run gate.** A run on chosen segments needs each approved, offers widening for a red flag
  whose activity a segment lacks (``NeedsWidening``, R92a) before any other fit refusal, then
  refuses a red flag left in no segment, then needs a ``passed`` row for the exact check key
  of (all approved detectors, the chosen versions, the current institution). A missing or
  failed check is started (in the app) and the run refused until it passes.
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
    from redflag_sim.stage_b.spec import SegmentRef
    from redflag_sim.world.institution import Profile

__all__ = ["ABOUT_KINDS", "NeedsWidening", "Preview", "SegmentsMixin", "WideningOffer"]

#: The institution's kind (R83): community bank or credit union, regional bank, large or global bank.
ABOUT_KINDS = ("community", "regional", "large")
MAX_ABOUT_LINES = 20
MAX_ABOUT_CHARS = 200
#: Segment ids are short, lower-case and plain (they never reach an observable column).
SEGMENT_ID = re.compile(r"[a-z][a-z0-9_]{1,47}")
SEGMENT_STATES = ("draft", "approved", "needs_review", "retired")
#: Check results that settle a check key; ``pending`` and ``failed`` don't.
FINAL = ("passed", "clashes")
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
        """Add the built-in templates as drafts, version 1, the first time the app starts (R94a)."""
        for t in BUILTIN.values():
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

    def _store_draft(self, template: SegmentTemplate, record: dict[str, Any]) -> int:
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
        about = int(self.institution_about().get("revision", 0))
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
        queues a check over every approved detector and template (R96). Returns the version."""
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
        if latest["state"] == "needs_review":
            raise NotAllowed(f"{template.name} needs review: {'; '.join(problems) or 'the institution changed'}. "
                             "Adjust it to make a new version, then approve that.")
        if latest["state"] != "draft":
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
    def _covered(detectors: Sequence[Sequence[Any]], templates: Sequence[SegmentTemplate],
                 institution: Sequence[Any]) -> list[tuple[str, tuple[SegmentTemplate, ...]]]:
        """The check keys one check over ``templates`` settles: each alone, then all of them mixed.

        ``detectors``: ``(flag_id, version, detector sha)``; ``institution``: ``(version, sha)``.
        """
        from redflag_sim.segments.checks import check_key

        temps = sorted(templates, key=lambda t: t.segment_id)
        subsets = [(t,) for t in temps] + ([tuple(temps)] if len(temps) > 1 else [])
        dets = [tuple(d) for d in detectors]
        return [(check_key(dets, [_ref(t) for t in s], int(institution[0]), str(institution[1])), s)
                for s in subsets]

    @staticmethod
    def _detector_refs(cards: Sequence[ApprovedCard]) -> list[list[Any]]:
        return [[c.card_id, c.version, c.detector_sha256] for c in cards]

    def _check_row(self, key: str) -> dict[str, Any] | None:
        row = self.store.one("SELECT * FROM segment_checks WHERE check_key = ?", key)
        if row is not None:
            row["detail"] = json.loads(row["detail"])
        return row

    def _write_check(self, key: str, subset: Sequence[SegmentTemplate], result: str, detail: dict[str, Any]) -> None:
        alone = subset[0] if len(subset) == 1 else None
        self.store.run(
            "INSERT INTO segment_checks(check_key, flag_id, segment_id, segment_version, result, detail, created) "
            "VALUES (?, NULL, ?, ?, ?, ?, ?) ON CONFLICT(check_key) DO UPDATE SET result = excluded.result, "
            "detail = excluded.detail, created = excluded.created",
            key, alone.segment_id if alone else None, alone.version if alone else None, result,
            json.dumps(detail), now())

    def queue_segment_checks(self, templates: Sequence[SegmentTemplate] | None = None) -> int | None:
        """Queue one ``segment_check`` over every approved detector and ``templates`` (default: every
        approved template). Returns the job id, or None when every key it would settle is settled."""
        templates = list(self.approved_segments() if templates is None else templates)
        if not templates:
            return None
        cards = self._approved_cards()
        institution = active_profile(self.paths)
        covered = self._covered(self._detector_refs(cards), templates, (institution.version, institution.sha256()))
        open_keys = [(k, s) for k, s in covered if (self._check_row(k) or {}).get("result") not in FINAL]
        if not open_keys:
            return None
        what = {
            "detectors": self._detector_refs(cards),
            "templates": [list(_ref(t)) for t in sorted(templates, key=lambda t: t.segment_id)],
            "institution": [institution.version, institution.sha256()],
        }
        if not cards:  # nothing to check: no approved detector can fire on these customers
            for key, subset in open_keys:
                self._write_check(key, subset, "passed", {**what, "clashes": []})
            return None
        job_id = jobs.submit(self.store, "segment_check", payload=what)
        for key, subset in open_keys:
            self._write_check(key, subset, "pending", {**what, "job": job_id})
        return job_id

    def run_segment_check_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        """The worker's side: run ``check_segments`` and settle each check key it covers."""
        from redflag_sim.segments import checks
        from redflag_sim.stage_b.accept import ApprovedDetector

        payload = job["payload"]
        templates = [self._pinned_template(*ref) for ref in payload["templates"]]
        current = {c.card_id: c for c in self._approved_cards()}
        cards = []
        problems = []
        for flag_id, version, sha in payload["detectors"]:
            card = current.get(flag_id)
            if card is None or (card.version, card.detector_sha256) != (version, sha):
                problems.append(flag_id)
            else:
                cards.append(card)
        institution = active_profile(self.paths)
        covered = self._covered(payload["detectors"], templates, payload["institution"])
        what = {k: payload[k] for k in ("detectors", "templates", "institution")}
        try:
            if problems:
                raise AppError(f"{', '.join(problems)} changed after this check was requested; a newer check "
                               "covers it.")
            if [institution.version, institution.sha256()] != payload["institution"]:
                raise AppError("The institution's settings changed after this check was requested.")
            jobs.progress(self.store, job["id"], "Checking the approved red flags against ordinary customers")
            clashes = checks.check_segments([ApprovedDetector.from_approved(c) for c in cards], templates,
                                            institution, self.paths.runs / f"segment_check_job{job['id']}")
        except Exception as exc:
            for key, subset in covered:
                row = self._check_row(key)
                if row is not None and row["result"] == "pending" and row["detail"].get("job") == job["id"]:
                    self._write_check(key, subset, "failed",
                                      {**what, "job": job["id"], "error": f"{type(exc).__name__}: {exc}"})
            raise
        for key, subset in covered:
            if (self._check_row(key) or {}).get("result") in FINAL:
                continue  # settled before: earlier results stay
            ids = {t.segment_id for t in subset}
            found = [c for c in clashes if set(c.segment_ids) <= ids and (len(subset) > 1 or len(c.segment_ids) == 1)]
            self._write_check(key, subset, "clashes" if found else "passed", {
                **what, "job": job["id"],
                "clashes": [{"flag_id": c.flag_id, "segment_ids": list(c.segment_ids), "kind": c.kind,
                             "example": c.example} for c in found],
            })
        return None, ""

    def segment_clashes(self, flag_ids: Sequence[str] | None, segment_ids: Sequence[str]) -> list[str]:
        """Plain clash examples for these red flags (all, when None or empty) and segments, from the
        settled checks of the segments' approved versions under today's detectors and institution."""
        templates = [t for t in self.approved_segments() if t.segment_id in set(segment_ids)]
        if not templates:
            return []
        wanted = set(flag_ids or ())
        institution = active_profile(self.paths)
        out: list[str] = []
        for key, _ in self._covered(self._detector_refs(self._approved_cards()), templates,
                                    (institution.version, institution.sha256())):
            row = self._check_row(key)
            for clash in row["detail"].get("clashes", []) if row else []:
                if (not wanted or clash["flag_id"] in wanted) and clash["example"] not in out:
                    out.append(clash["example"])
        return out

    # ------------------------------------------------------------------ widening (R92a)
    def _missing_kinds(self, card: Card, template: SegmentTemplate, institution: Profile) -> tuple[str, ...]:
        """Kinds ``template`` would need for ``card`` to fit, among those its settings can make at this
        institution; empty when it fits or can't be widened to fit."""
        makeable = set()
        for setting in SETTINGS.values():
            if template.customer_type in setting.customer_types:
                makeable |= {k for k in setting.kinds if k == fit.FOREIGN or k in institution.offered}
        missing: set[str] = set()
        for kinds in fit.condition_kinds(card):
            if not kinds or kinds & template.kinds():
                continue
            addable = kinds & makeable
            if not addable:
                return ()
            missing |= addable
        return tuple(k for k in _KIND_ORDER if k in missing)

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
        self._audit(f"segment:{segment_id}", "segment_widening_requested", template.version,
                    {"flag_id": flag_id, "added_kinds": list(missing), "job": job_id, "by": getpass.getuser()})
        return job_id

    def run_segment_draft_job(self, job: dict[str, Any]) -> tuple[dict[str, int] | None, str]:
        raise AppError("Drafting customer segments with the AI isn't available yet. Adjust the segment's settings "
                       "instead, then approve the new version.")

    # ------------------------------------------------------------------ the run gate (R94, R96)
    def segment_run_gate(
        self, flag_ids: Sequence[str], segment_ids: Sequence[str] | None,
        left_out: Mapping[str, Sequence[str]] | None = None, *, start_missing: bool = True,
    ) -> tuple[list[SegmentTemplate], dict[str, list[str]]]:
        """The chosen segments' approved templates and the canonical ``left_out``, or a refusal.

        Order: each segment approved; widening offers (``NeedsWidening``); a red flag left in no
        segment; the check for the exact key. ``start_missing`` starts a missing or failed check.
        """
        from redflag_sim.stage_b.allocate import AllocationError, eligible_segments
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
                raise AppError(f"A red flag you left out of a segment isn't in this run ({flag}).")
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
        self._require_check(templates, institution, start_missing=start_missing)
        return templates, left

    def _require_check(self, templates: Sequence[SegmentTemplate], institution: Profile, *,
                       start_missing: bool) -> None:
        cards = self._approved_cards()
        if not cards:
            return
        key = self._covered(self._detector_refs(cards), templates,
                            (institution.version, institution.sha256()))[-1][0]  # the whole choice
        row = self._check_row(key)
        if row is not None and row["result"] == "passed":
            return
        if row is not None and row["result"] == "clashes":
            examples = " ".join(c["example"] for c in row["detail"].get("clashes", []))
            raise NotAllowed("These customer segments clash with approved red flags, so the run can't start: "
                             f"{examples} Adjust the segment, or send the red flag back for review.")
        if row is not None and row["result"] == "pending":
            job = jobs.get(self.store, row["detail"].get("job", 0))
            if job is not None and job["state"] in jobs.ACTIVE:
                raise NotAllowed("The app is still checking these customer segments against the approved red "
                                 "flags. Start the run when the check finishes.")
            error = (job or {}).get("error") or "the check stopped"
            row = {"result": "failed", "detail": {"error": error}}
        again = "It has started again; start the run when it finishes." if start_missing else \
            "Open the app to check them again."
        if start_missing:
            self.queue_segment_checks(templates)
        if row is not None:
            raise NotAllowed(f"The check of these customer segments against the approved red flags didn't finish "
                             f"({row['detail'].get('error') or 'no reason recorded'}). {again}")
        raise NotAllowed("These customer segments haven't been checked against the approved red flags yet. "
                         + ("The check has started; start the run when it finishes." if start_missing else
                            "Open the app to check them."))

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
