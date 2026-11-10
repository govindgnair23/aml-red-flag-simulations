"""Turn a Stage A run into at most 8 human-readable scenarios (R30).

A scenario is one built world the user judges: a one-line story, only the relevant
transactions (evidence plus anything the detector cited), the deciding transactions
highlighted, and the verdict the detector gave (Flagged / Not flagged).

Selection:

1. the positive;
2. for the 2–3 most important parameters (linked parameters in card order), the
   passing variant nearest the threshold on each side (flagged and not flagged);
3. any variant the detector got wrong in an earlier attempt of this run but got
   right in the final one.

Scenarios are plain data (``to_dict``), so the app can store them after the run's
work directory is gone.
"""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from redflag_sim.cards import Card
from redflag_sim.cards.render import format_value
from redflag_sim.stage_a.examples import POSITIVE

if TYPE_CHECKING:
    from redflag_sim.stage_a.pipeline import StageAResult
    from redflag_sim.stage_a.sweep import VariantOutcome

MAX_SCENARIOS = 8
_LIMIT = {">=": "at least", ">": "more than", "<=": "at most", "<": "below", "==": "exactly", "!=": "not"}
IMPORTANT_PARAMS = 3


@dataclass(frozen=True)
class ScenarioRow:
    txn_id: str
    when: str
    account: str
    what: str
    direction: str
    amount: str
    where: str


@dataclass(frozen=True)
class Scenario:
    id: str
    story: str
    #: What the detector did: "Flagged" or "Not flagged".
    verdict: str
    #: What the card says should happen ("fire" / "silent").
    expected: str
    rows: tuple[ScenarioRow, ...]
    deciding_ids: tuple[str, ...]
    settings: dict[str, Any] = field(default_factory=dict)
    params: tuple[str, ...] = ()
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["rows"] = [asdict(r) for r in self.rows]
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Scenario:
        return cls(
            id=data["id"], story=data["story"], verdict=data["verdict"], expected=data["expected"],
            rows=tuple(ScenarioRow(**r) for r in data["rows"]), deciding_ids=tuple(data["deciding_ids"]),
            settings=dict(data.get("settings") or {}), params=tuple(data.get("params") or ()),
            reason=data.get("reason", ""),
        )


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _plain_code(code: str) -> str:
    return code.replace("_", " ").capitalize().replace("Atm", "ATM").replace("Ach", "ACH").replace("P2p", "P2P")


def scenario_rows(observable_dir: Path, txn_ids: set[str]) -> tuple[ScenarioRow, ...]:
    """The given transactions, phrased for a non-technical reader (accounts as A, B, C)."""
    accounts = {r["account_id"]: chr(ord("A") + i) for i, r in enumerate(_read(observable_dir / "accounts.csv"))}
    branches = {r["branch_id"]: f"{r['city']}, {r['state']}" for r in _read(observable_dir / "branches.csv")}
    rows = []
    for r in _read(observable_dir / "transactions.csv"):
        if r["txn_id"] not in txn_ids:
            continue
        when = datetime.fromisoformat(r["ts"])
        rows.append(ScenarioRow(
            txn_id=r["txn_id"],
            when=when.strftime("%a %d %b %Y %H:%M"),
            account=f"Account {accounts.get(r['account_id'], '?')}",
            what=_plain_code(r["code"]),
            direction="in" if r["direction"] == "credit" else "out",
            amount=f"${float(r['amount']):,.2f}",
            where=branches.get(r["branch_id"], "") if r["branch_id"] else "",
        ))
    return tuple(rows)


def _deciding(card: Card, run, result, params: tuple[str, ...]) -> set[str]:
    if result is not None and result.ok and result.fired:
        return {t for hit in result.hits for t in hit.txn_ids}
    filters = [card.dimension(d.name).measure or {} for d in card.variation_dimensions
               if set(d.params) & set(params)]
    rows = _read(run.observable_dir / "transactions.csv")
    evidence = set(run.evidence_txn_ids)
    picked = {
        r["txn_id"] for r in rows if r["txn_id"] in evidence and (not filters or any(
            (f.get("code") in (None, r["code"])) and (f.get("direction") in (None, r["direction"]))
            for f in filters
        ))
    }
    return picked or evidence


def _setting_phrase(card: Card, key: str, value: Any) -> str:
    for d in card.variation_dimensions:
        if key == f"{d.name}_start_time":
            return f"the first one at {value}"
        if key == f"{d.name}_end_time":
            return f"the last one at {value}"
        if key == d.name:
            label = (d.description or d.name.replace("_", " ")).rstrip(".")
            shown = value
            if d.params:
                p = card.param(d.params[0])
                if p.unit == "usd":
                    shown = f"${value:,.2f}"
                elif p.unit == "ratio":
                    shown = f"{value * 100:g}%"
            return f"{label[0].lower()}{label[1:]}: {shown}"
    return f"{key}: {value}"


def story_for(card: Card, settings: dict[str, Any], base: str) -> str:
    if not settings:
        return base
    changes = "; ".join(_setting_phrase(card, k, v) for k, v in settings.items())
    return f"Like the main example, but {changes}."


def _scenario(card: Card, sid: str, run, result, expected: str, settings, params, story, reason) -> Scenario:
    deciding = _deciding(card, run, result, tuple(params))
    cited = {t for hit in result.hits for t in hit.txn_ids} if result is not None and result.ok else set()
    shown = set(run.evidence_txn_ids) | cited
    return Scenario(
        id=sid, story=story,
        verdict="Flagged" if result is not None and result.ok and result.fired else "Not flagged",
        expected=expected, rows=scenario_rows(run.observable_dir, shown),
        deciding_ids=tuple(sorted(deciding & shown)), settings=dict(settings), params=tuple(params),
        reason=reason,
    )


def _nearest(card: Card, outcomes: list[VariantOutcome], ref: str, expected: str) -> VariantOutcome | None:
    p = card.param(ref)
    candidates = []
    for o in outcomes:
        if o.status != "pass" or o.expected != expected or o.variant.params != (ref,):
            continue
        dims = [d.name for d in card.dimensions_for(ref) if d.name in o.variant.settings]
        if not dims:
            continue
        value = o.variant.settings[dims[0]]
        if isinstance(value, int | float):
            timing = sum(1 for k in o.variant.settings if k.endswith("_time"))
            candidates.append((abs(value - p.value), timing, o.variant.name, o))
    return min(candidates, key=lambda c: c[:3])[3] if candidates else None


def select_scenarios(card: Card, result: StageAResult, *, limit: int = MAX_SCENARIOS) -> list[Scenario]:
    """At most ``limit`` scenarios for the behavior page; always includes the positive."""
    final = result.final_detector
    positive = result.examples.runs.get(POSITIVE)
    if final is None or positive is None or not positive.ok:
        return []
    pos_outcome = next(o for o in final.outcomes if o.run.name == POSITIVE)
    scenarios = [_scenario(card, POSITIVE, positive, pos_outcome.result, "fire", {}, (), positive.description,
                           "The main example: every condition holds.")]
    sweep = final.sweep
    picked: list[tuple[VariantOutcome, str]] = []
    if sweep is not None:
        outcomes = list(sweep.outcomes)
        linked = [ref for d in card.variation_dimensions for ref in d.params]
        for ref in list(dict.fromkeys(linked))[:IMPORTANT_PARAMS]:
            p = card.param(ref)
            for side in ("fire", "silent"):
                o = _nearest(card, outcomes, ref, side)
                if o is not None:
                    word = "just meets" if side == "fire" else "just misses"
                    picked.append((o, f"It {word} the limit: {_LIMIT[p.comparison]} {format_value(p)}."))
        earlier = {o.variant.name for a in result.attempts[:-1] if a.sweep for o in a.sweep.detector_failures}
        for o in outcomes:
            if o.variant.name in earlier and o.status == "pass":
                picked.append((o, "The detector got this wrong at first and was corrected."))
    seen = {POSITIVE}
    for o, reason in picked:
        if len(scenarios) >= limit:
            break
        if o.variant.name in seen:
            continue
        seen.add(o.variant.name)
        scenarios.append(_scenario(
            card, o.variant.name, o.vrun.run, o.result, o.expected or "", o.variant.settings, o.variant.params,
            story_for(card, o.variant.settings, positive.description), reason,
        ))
    return scenarios
