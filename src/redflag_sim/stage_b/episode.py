"""Episode scripts: building them in the sandbox (no detectors are involved).

An episode script has the same shape as a card's positive example::

    SEED = <the slot's seed>
    BRANCH_SEED = <the run's branch seed>
    def build(settings=None) -> World:
        world = World(seed=SEED, branch_seed=BRANCH_SEED)
        ...
        world.intervene(..., evidence="<flag id>", settings={...})
        return world

``run_build`` runs a script with ``build(settings)`` under ``sandbox.run_script`` and
keeps the exported world. Its run root holds only the script, the driver and the
settings file, and its inputs only the institution profile and (runs with segments) the
slot's own true profiles (``inputs/profiles.json``): never a card, a detector or another
slot's profiles.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from pathlib import Path
from typing import Any

from redflag_sim.cards import Card
from redflag_sim.institution_runtime import active_profile, finish_build, sandbox_inputs
from redflag_sim.sandbox import SCRIPT_IMPORTS, run_script
from redflag_sim.stage_a.examples import settings_mismatches
from redflag_sim.stage_a.oracle import expected_verdict
from redflag_sim.stage_b.spec import Slot, SlotFlag
from redflag_sim.world.institution import Profile
from redflag_sim.world.measure import branch_states, measure, measure_rows, read_csv
from redflag_sim.world.realism import mechanical_times

_DRIVER = Path(__file__).with_name("_episode_driver.py")
#: The slot's true profiles, as the sandbox sees them (``inputs/profiles.json``).
PROFILES_INPUT = "profiles.json"
#: The segment check's replay override, as the sandbox sees it (``inputs/normal_override.json``, R96).
NORMAL_OVERRIDE_INPUT = "normal_override.json"
BUILD_TIMEOUT = 120.0


@dataclass(frozen=True)
class BuildRun:
    script: Path
    ok: bool
    error: str = ""
    #: The exported world (``observable/`` and ``answer/``), when the build succeeded.
    world_dir: Path | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def interventions(self) -> list[dict[str, Any]]:
        return list(self.meta.get("interventions") or [])


def run_build(
    script: Path,
    out_dir: Path,
    *,
    settings: dict[str, Any] | None = None,
    timeout: float = BUILD_TIMEOUT,
    institution: Profile | None = None,
    profiles: Sequence[Mapping[str, Any]] = (),
    normal_override: Mapping[str, Any] | None = None,
) -> BuildRun:
    """Run ``script`` in the sandbox; its exported world lands under ``out_dir``.

    ``profiles``: the slot's true profiles, pinned as ``inputs/profiles.json`` (the script
    addresses them by index). ``normal_override``: ``{"profile": <true profile>, "customer": n}``
    (``inputs/normal_override.json``): the profile's ordinary activity replaces that of the
    ``n``-th customer created, the positive's evidence owner (the segment check, R96); the
    build's meta then says which customer it reached (``override_customer``).
    """
    if out_dir.exists():
        shutil.rmtree(out_dir)
    files = {"episode.py": script}
    profile = institution if institution is not None else active_profile()
    settings_dir = Path(tempfile.mkdtemp(prefix="redflag-settings-"))
    inputs = sandbox_inputs(profile, settings_dir)
    if profiles:
        inputs[PROFILES_INPUT] = settings_dir / PROFILES_INPUT
        inputs[PROFILES_INPUT].write_text(json.dumps([dict(p) for p in profiles], sort_keys=True), encoding="utf-8")
    if normal_override is not None:
        inputs[NORMAL_OVERRIDE_INPUT] = settings_dir / NORMAL_OVERRIDE_INPUT
        inputs[NORMAL_OVERRIDE_INPUT].write_text(json.dumps(dict(normal_override), sort_keys=True),
                                                 encoding="utf-8")
    if settings is not None:
        files["settings.json"] = settings_dir / "settings.json"
        files["settings.json"].write_text(json.dumps(settings))
    try:
        result = run_script(
            _DRIVER,
            files=files,
            inputs=inputs,
            allowed_imports=SCRIPT_IMPORTS | {"episode"},
            timeout=timeout,
            root=out_dir / "sandbox",
        )
    finally:
        shutil.rmtree(settings_dir, ignore_errors=True)
    if not result.ok:
        return BuildRun(script, ok=False, error=result.error)
    if "meta.json" not in result.outputs:
        return BuildRun(script, ok=False, error="the script exited before build() finished (no world was exported)")
    meta = json.loads(result.outputs["meta.json"].read_text())
    world_dir = result.workdir / "out" / "world"
    problem = finish_build(world_dir, profile)
    if problem:
        return BuildRun(script, ok=False, error=problem)
    return BuildRun(script, ok=True, world_dir=world_dir, meta=meta)


# --------------------------------------------------------------------------- checking
#: Stats re-measured over *all* rows of the same kind in the window (the clean-window rule).
CLEAN_STATS = frozenset({"count", "amount", "span_days"})
#: Stats recorded both ways but never failed when the condition has no confirmed scope: an
#: unscoped ratio counts every debit, ordinary spending included. With a scope (R62) the ratio
#: counts only the scoped debits, so untagged scoped debits in the window are a clean-window problem.
EXEMPT_STATS = frozenset({"debit_credit_ratio"})
#: An amount setting is a typical amount: the tagged postings may vary this share either side of it.
AMOUNT_SPREAD = 0.10
#: A customer's first posting may come this many days after the slot's history start.
HISTORY_SLACK_DAYS = 31


@dataclass(frozen=True)
class FlagReport:
    """One targeted flag, measured on the rows tagged with its id."""

    flag_id: str
    tagged_txn_ids: tuple[str, ...]
    account_ids: tuple[str, ...]
    customer_ids: tuple[str, ...]
    first_day: date | None
    last_day: date | None
    requested: dict[str, Any]
    #: Measured on the tagged rows.
    realized: dict[str, Any]
    #: Re-measured on every row of the same kind on the evidence accounts inside the window.
    window: dict[str, Any]
    #: Dimensions recorded both ways but not checked: ``{dim: {"tagged": x, "window": y}}``.
    exempt: dict[str, dict[str, Any]]
    mismatches: tuple[str, ...]
    clean_mismatches: tuple[str, ...]
    verdict: str | None
    failing: tuple[str, ...]
    undefined: tuple[str, ...]
    problems: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        out = {k: getattr(self, k) for k in self.__dataclass_fields__}
        for key in ("first_day", "last_day"):
            out[key] = out[key].isoformat() if out[key] else None
        return out


@dataclass(frozen=True)
class EpisodeReport:
    """What ``run_episode`` found. ``problems`` is generator-facing text; nothing about detectors."""

    slot: Slot
    built: bool
    error: str = ""
    world_dir: Path | None = None
    flags: tuple[FlagReport, ...] = ()
    issues: tuple[str, ...] = ()
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def error_problem(self) -> str:
        return f"The script failed to build its world: {self.error}"

    @property
    def problems(self) -> list[str]:
        return [self.error_problem] if not self.built else list(self.issues)

    @property
    def ok(self) -> bool:
        return self.built and not self.issues

    def flag(self, flag_id: str) -> FlagReport:
        for f in self.flags:
            if f.flag_id == flag_id:
                return f
        raise KeyError(flag_id)

    def format(self) -> str:
        """The report as the generator sees it."""
        if not self.built:
            return f"ERROR: {self.error_problem}"
        lines = ["OK: the episode built and every check passed." if self.ok else
                 f"The episode built, with {len(self.issues)} problem(s) to fix."]
        for f in self.flags:
            lines.append(f"\nFlag {f.flag_id}: {len(f.tagged_txn_ids)} tagged transaction(s), "
                         f"{f.first_day or '-'} to {f.last_day or '-'}; card verdict: {f.verdict or 'undecided'}")
            for key, wanted in sorted(f.requested.items()):
                lines.append(f"  {key}: asked {wanted!r}, built {f.realized.get(key)!r}")
        if self.issues:
            lines.append("\nProblems:")
            lines += [f"- {p}" for p in self.issues]
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot": self.slot.to_dict(),
            "built": self.built,
            "error": self.error,
            "flags": [f.to_dict() for f in self.flags],
            "problems": self.problems,
        }


def _day(row: dict[str, str]) -> date:
    return date.fromisoformat(row["ts"][:10])


def _condition_phrase(card: Card, ref: str) -> str:
    cid = ref.partition(".")[0]
    return f"{cid} ({card.condition(cid).text.strip()})"


def measured(card: Card) -> list[tuple[str, dict[str, Any]]]:
    """Each measured dimension with the confirmed scope of its condition (``Card.measure_for``).

    Every Stage B party (episode checks, acceptance, feasibility) measures through this, so it
    counts the same transactions as Stage A and the detector author.
    """
    return [(d.name, spec) for d in card.variation_dimensions if (spec := card.measure_for(d))]


def amount_band(wanted: Any) -> tuple[float, float] | None:
    """The amounts an amount setting allows: ``AMOUNT_SPREAD`` either side of it."""
    if isinstance(wanted, bool) or not isinstance(wanted, int | float):
        return None
    return round(wanted * (1 - AMOUNT_SPREAD), 2), round(wanted * (1 + AMOUNT_SPREAD), 2)


def slot_mismatches(card: Card, requested: Mapping[str, Any], realized: Mapping[str, Any]) -> list[str]:
    """Stage B's settings check: as Stage A's, except an amount allows a band, not one exact value.

    Identical evidence amounts to the cent are unrealistic and give a monitoring system or an
    investigator a shortcut the card doesn't describe.
    """
    stats = {d.name: (d.measure or {}).get("stat") for d in card.variation_dimensions}
    exact = {k: v for k, v in requested.items() if stats.get(k) != "amount"}
    problems = settings_mismatches(card, exact, dict(realized))
    for key, wanted in sorted(requested.items()):
        if stats.get(key) != "amount" or wanted is None or key not in realized:
            continue
        band, got = amount_band(wanted), realized[key]
        lo, hi = got if isinstance(got, list) else (got, got)
        if band is None or lo is None or not band[0] <= lo <= hi <= band[1]:
            problems.append(f"{key}: asked for amounts around {wanted!r} (between {band[0] if band else '?'} and "
                            f"{band[1] if band else '?'}), built {got!r}")
    return problems


def check_flag(
    card: Card, flag: SlotFlag, rows: list[dict[str, str]], tags: dict[str, str],
    owners: dict[str, str], states: dict[str, str],
) -> FlagReport:
    tagged = [r for r in rows if tags.get(r["txn_id"]) == flag.flag_id]
    accounts = sorted({r["account_id"] for r in tagged})
    customers = sorted({owners[a] for a in accounts})
    realized = measure_rows(measured(card), tagged, states)
    # Detectors group by customer as well as by account, so the clean window covers every
    # account of the customers carrying the flag.
    in_window = [
        r for r in rows
        if owners.get(r["account_id"]) in customers and flag.window_start <= _day(r) <= flag.window_end
    ]
    tagged_ids = {r["txn_id"] for r in tagged}
    window: dict[str, Any] = {}
    exempt: dict[str, dict[str, Any]] = {}
    clean: list[str] = []
    for d in card.variation_dimensions:
        spec = card.measure_for(d)
        stat = (spec or {}).get("stat")
        if not spec or not tagged:
            continue
        if stat in EXEMPT_STATS and not spec.get("scope"):
            exempt[d.name] = {"tagged": realized.get(d.name),
                              "window": measure(d.name, spec, in_window, states)[d.name]}
        elif stat in EXEMPT_STATS:
            # Scoped ratio: the tagged credits against every scoped debit in the window.
            rows_again = [r for r in in_window if r["txn_id"] in tagged_ids or r["direction"] == "debit"]
            again = measure(d.name, spec, rows_again, states)[d.name]
            window[d.name] = again
            if again != realized.get(d.name):
                codes = ", ".join(spec["scope"]["codes"])
                clean.append(
                    f"{d.name}: the tagged activity gives {realized.get(d.name)!r}, but counting every "
                    f"{codes} debit on the same customer's accounts in the window gives {again!r}"
                )
        elif stat in CLEAN_STATS and spec.get("code"):
            again = measure(d.name, spec, in_window, states)[d.name]
            window[d.name] = again
            if again != realized.get(d.name):
                clean.append(
                    f"{d.name}: the tagged activity gives {realized.get(d.name)!r}, but all "
                    f"{spec['code']} activity on the same customer's accounts in the window gives {again!r}"
                )
    mismatches = slot_mismatches(card, flag.settings, realized) if tagged else []
    verdict = expected_verdict(card, realized) if tagged else None
    problems: list[str] = []
    fid = flag.flag_id
    problems += [f"Flag {fid} settings: {m}" for m in mismatches]
    problems += [
        f"Flag {fid}: untagged activity of the same kind inside its window ({flag.window_start}..{flag.window_end}) "
        f"changes what the red flag looks like; keep it out or tag it. {c}" for c in clean
    ]
    for phrase in dict.fromkeys(_condition_phrase(card, r) for r in (verdict.within_margin if verdict else ())):
        problems.append(
            f"Flag {fid}: the tagged activity is too close to a \"roughly\" threshold in {phrase}; inside its "
            "margin the card does not say whether the red flag is present. Move it clearly past the "
            "threshold, by more than the margin."
        )
    if verdict is not None and verdict.expected not in ("fire", "either"):
        for phrase in dict.fromkeys(_condition_phrase(card, r) for r in verdict.failing):
            problems.append(f"Flag {fid}: the tagged activity does not meet {phrase}")
        undecided = [*verdict.undefined, *(c.ref for c in verdict.checks if c.indeterminate)]
        for phrase in dict.fromkeys(_condition_phrase(card, r) for r in undecided):
            problems.append(f"Flag {fid}: make this setting unambiguous: {phrase}")
    outside = [r for r in tagged if not flag.window_start <= _day(r) <= flag.window_end]
    if outside:
        problems.append(
            f"Flag {fid}: {len(outside)} tagged transaction(s) fall outside its window "
            f"{flag.window_start}..{flag.window_end}"
        )
    problems += [f"Flag {fid}: {p}" for p in
                 mechanical_times((r["code"], datetime.fromisoformat(r["ts"])) for r in tagged)]
    days = sorted(_day(r) for r in tagged)
    return FlagReport(
        flag_id=fid,
        tagged_txn_ids=tuple(r["txn_id"] for r in tagged),
        account_ids=tuple(accounts),
        customer_ids=tuple(customers),
        first_day=days[0] if days else None,
        last_day=days[-1] if days else None,
        requested=dict(flag.settings),
        realized=realized,
        window=window,
        exempt=exempt,
        mismatches=tuple(mismatches),
        clean_mismatches=tuple(clean),
        verdict=verdict.expected if verdict else None,
        failing=verdict.failing if verdict else (),
        undefined=verdict.undefined if verdict else (),
        problems=tuple(problems),
    )


def _components(rows: list[dict[str, str]], owners: dict[str, str]) -> dict[str, str]:
    """Customer -> component representative, joining customers that move money between them."""
    parent = {c: c for c in owners.values()}

    def find(c: str) -> str:
        while parent[c] != c:
            parent[c] = parent[parent[c]]
            c = parent[c]
        return c

    for r in rows:
        other = r.get("counterparty_account") or ""
        if other in owners:
            a, b = find(owners[r["account_id"]]), find(owners[other])
            parent[a] = b
    return {c: find(c) for c in parent}


def _arrangement_problems(slot: Slot, reports: list[FlagReport], rows, owners) -> list[str]:
    carried = [r for r in reports if r.customer_ids]
    customers = sorted({c for r in carried for c in r.customer_ids})
    if slot.arrangement == "same_customer" and len(customers) > 1:
        return [(f"The slot is same_customer: every flag's tagged activity must be on one customer's accounts; "
                 f"it is on {len(customers)} customers.")]
    if slot.arrangement == "linked":
        if len(customers) == 1:
            return [("The slot is linked: the flags must be carried by different customers, connected by "
                     "money the episode moves between them; they are all on one customer.")]
        component = _components(rows, owners)
        if len({component[c] for c in customers}) > 1:
            return [("The slot is linked, but no transfer connects the customers carrying its flags; add "
                     "transfers between their accounts (world.transfer) that are part of the story.")]
    return []


def _timing_problems(slot: Slot, reports: list[FlagReport]) -> list[str]:
    spans = sorted((r.first_day, r.last_day, r.flag_id) for r in reports if r.first_day and r.last_day)
    out = []
    if slot.timing == "sequential":
        for (a0, a1, a), (b0, b1, b) in pairwise(spans):
            if b0 <= a1:
                out.append(f"The slot is sequential, but the activity of {a} ({a0}..{a1}) and {b} ({b0}..{b1}) "
                           "overlap.")
            elif (b0 - a1).days - 1 < slot.min_gap_days:
                out.append(f"The slot is sequential: only {(b0 - a1).days - 1} day(s) separate {a} and {b}; "
                           f"this slot needs at least {slot.min_gap_days}.")
    elif slot.timing == "concurrent":
        for i, (a0, a1, a) in enumerate(spans):
            for b0, b1, b in spans[i + 1:]:
                if not (a0 <= b1 and b0 <= a1):
                    out.append(f"The slot is concurrent, but the activity of {a} ({a0}..{a1}) and {b} "
                               f"({b0}..{b1}) do not overlap.")
    return out


def _history_problems(slot: Slot, rows, owners, customers: list[dict[str, str]]) -> list[str]:
    out = []
    latest_first = slot.history_start + timedelta(days=HISTORY_SLACK_DAYS)
    by_customer: dict[str, list[date]] = {}
    for r in rows:
        by_customer.setdefault(owners[r["account_id"]], []).append(_day(r))
    for c in customers:
        days = by_customer.get(c["customer_id"])
        who = f"{c['name']} ({c['customer_id']})"
        if not days:
            out.append(f"Customer {who} has no history; give every customer ordinary activity from "
                       f"{slot.history_start}.")
        elif min(days) > latest_first:
            out.append(f"Customer {who}'s history starts {min(days)}; it must start by {slot.history_start} "
                       f"(at least 6 months before the first red flag window).")
    early = [r for r in rows if _day(r) < slot.history_start]
    if early:
        out.append(f"{len(early)} transaction(s) fall before the slot's history start {slot.history_start}.")
    if slot.period_end is not None:
        late = [r for r in rows if _day(r) > slot.period_end]
        if late:
            out.append(f"{len(late)} transaction(s) fall after the run period ends ({slot.period_end}).")
    return out


def _profile_problems(slot: Slot, run: BuildRun) -> list[str]:
    """Runs with segments: every bank customer comes from its own slot profile, and its ordinary
    activity matches that profile over the slot's history period (``history_start`` to
    ``period_end``) outside every intervention window of the episode (R91a).

    The profiles are the slot's (the parent's copy), never the script's word: the exported
    ``answer/true_profiles.json`` only says which customer claims which profile.
    """
    if not slot.profiles or run.world_dir is None:
        return []
    from redflag_sim.segments.truth import TrueProfile, TrueProfileError
    from redflag_sim.segments.verify import mismatches

    world_dir = run.world_dir
    customers = read_csv(world_dir / "observable" / "customers.csv")
    accounts = read_csv(world_dir / "observable" / "accounts.csv")
    rows = read_csv(world_dir / "observable" / "transactions.csv")
    path = world_dir / "answer" / "true_profiles.json"
    claimed = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    pinned = [dict(p) for p in slot.profiles]
    windows = []
    for iv in run.interventions:
        w0, w1 = iv.get("window") or (None, None)
        if w0 and w1:
            windows.append((date.fromisoformat(str(w0)[:10]), date.fromisoformat(str(w1)[:10])))
    # The slot's whole history period, so months a script left empty count as a shortfall.
    period = (slot.history_start, slot.period_end) if slot.period_end is not None else None
    use = ("Create every bank customer with world.add_profiled_customer(n, history_start=..., end=...), "
           "where n indexes slot.json's profiles, each used once.")
    out: list[str] = []
    seen: dict[int, str] = {}
    for c in customers:
        cid = c["customer_id"]
        who = f"{c['name']} ({cid})"
        raw = claimed.get(cid)
        index = next((i for i, p in enumerate(pinned) if raw == p), None)
        if index is None:
            out.append(f"Customer {who} was not created from one of the slot's profiles. {use}")
            continue
        if index in seen:
            out.append(f"Customers {seen[index]} and {who} were both created from slot profile {index}. {use}")
            continue
        seen[index] = who
        try:
            profile = TrueProfile.from_dict(pinned[index])
        except TrueProfileError as exc:  # the slot's own profile: a planning bug, not the script's
            out.append(f"Slot profile {index} is malformed: {exc}")
            continue
        out += _declared_problems(c, who, profile, index)
        own = [a["account_id"] for a in accounts if a["customer_id"] == cid]
        found = mismatches(profile, rows, own, exclude=windows, period=period)
        if found:
            out.append(
                f"Customer {who}'s ordinary activity outside the red flag windows no longer matches slot profile "
                f"{index}: {'; '.join(found)}. Leave the profile's everyday activity to the world (no "
                "apply_normal_model or extra ordinary postings for this customer); change it only inside a "
                "red flag window, with world.intervene."
            )
    return out


def _declared_problems(customer: Mapping[str, str], who: str, profile: Any, index: int) -> list[str]:
    """A profiled customer's observable declared fields must be the ones its profile gives (R93a)."""
    from redflag_sim.segments.activity import declared_fields

    declared = declared_fields(profile)
    found = []
    if customer.get("type") != profile.customer_type:
        found.append(f"customer type {customer.get('type')!r} (the profile says {profile.customer_type!r})")
    if customer.get("occupation_or_industry") != declared["occupation"]:
        found.append(f"occupation {customer.get('occupation_or_industry')!r} (the profile declares "
                     f"{declared['occupation']!r})")
    try:
        volume = Decimal(customer.get("expected_monthly_volume") or "NaN")
    except InvalidOperation:
        volume = Decimal("NaN")
    if volume.is_nan() or volume != Decimal(declared["expected_monthly_volume"]):
        found.append(f"expected monthly volume {customer.get('expected_monthly_volume')!r} (the profile declares "
                     f"{declared['expected_monthly_volume']})")
    if not found:
        return []
    return [(f"Customer {who}'s declared fields differ from slot profile {index}: {'; '.join(found)}. Leave "
             "the customer as world.add_profiled_customer made it; don't change its type, occupation or "
             "expected monthly volume.")]


def check_episode(slot: Slot, cards: Mapping[str, Card], run: BuildRun) -> EpisodeReport:
    """Measure a built episode against its slot. Reads only the exported CSVs and the build meta."""
    if not run.ok or run.world_dir is None:
        return EpisodeReport(slot, built=False, error=run.error)
    world_dir = run.world_dir
    rows = read_csv(world_dir / "observable" / "transactions.csv")
    customers = read_csv(world_dir / "observable" / "customers.csv")
    owners = {a["account_id"]: a["customer_id"] for a in read_csv(world_dir / "observable" / "accounts.csv")}
    tags = {e["txn_id"]: e["tag"] for e in read_csv(world_dir / "answer" / "evidence.csv")}
    states = branch_states(world_dir)
    issues: list[str] = []
    if run.meta.get("seed") != slot.seed:
        issues.append(f"Build the world with World(seed=SEED, ...) where SEED = {slot.seed} (the slot's seed); "
                      f"it used {run.meta.get('seed')}.")
    if run.meta.get("branch_seed") != slot.branch_seed:
        issues.append(f"Build the world with World(..., branch_seed=BRANCH_SEED) where BRANCH_SEED = "
                      f"{slot.branch_seed} (the run's branch seed); it used {run.meta.get('branch_seed')}.")
    present = set(tags.values())
    for flag_id in slot.flag_ids:
        if flag_id not in present:
            issues.append(f"Flag {flag_id}: no transactions are tagged for it (use evidence=\"{flag_id}\").")
    for tag in sorted(present - set(slot.flag_ids)):
        issues.append(f"Tag {tag!r} is not one of this slot's flags ({', '.join(slot.flag_ids)}); tag each "
                      "flag's activity with evidence=\"<flag id>\" and nothing else.")
    reports = [check_flag(cards[f.flag_id], f, rows, tags, owners, states) for f in slot.flags]
    for r in reports:
        issues.extend(r.problems)
    issues += _arrangement_problems(slot, reports, rows, owners)
    issues += _timing_problems(slot, reports)
    issues += _history_problems(slot, rows, owners, customers)
    issues += _profile_problems(slot, run)
    return EpisodeReport(slot, True, world_dir=world_dir, flags=tuple(reports), issues=tuple(issues), meta=run.meta)


def run_episode(
    script: Path, slot: Slot, cards: Mapping[str, Card], out_dir: Path, *, institution: Profile | None = None
) -> EpisodeReport:
    """Build ``script`` in the sandbox and check it against ``slot``. Never runs a detector.

    The sandbox gets the slot's own true profiles (``slot.profiles``) and nothing else of the run's.
    """
    return check_episode(slot, cards, run_build(script, out_dir, institution=institution, profiles=slot.profiles))
