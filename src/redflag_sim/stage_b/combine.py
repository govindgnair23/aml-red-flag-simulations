"""Combine accepted episodes and the background into one run dataset, cut it, and re-check it.

- **Combine:** the union of every source's observable tables (and of their
  ``answer/true_profiles.json``, for the answer key). Every world in a run shares
  one branch table (the run's branch seed), so ``branches.csv`` appears once; a source with
  a different branch table is refused. IDs are not remapped and dates are not shifted, so
  an ID that appears in two sources fails loudly, as does a foreign key that doesn't
  resolve or a red flag name or evidence tag in any observable value.
- **Cuts:** one per episode for investigators: its customers, a deterministic sample of
  ``CUT_SAMPLE`` background customers, their accounts and transactions, and all branches.
- **Final check:** every approved detector runs on the combined data and on each cut.
  Every accepted label must still fire with its evidence covered, and every hit must be
  explained by one episode's label or masked flag. A hit on background customers, a hit
  that spans two episodes (interference) or a label that no longer fires is a problem.

Everything here is deterministic: same sources and seed, byte-identical output.
"""

from __future__ import annotations

import csv
import json
import shutil
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from redflag_sim.detect import Hit, run_detector
from redflag_sim.stage_b.accept import ApprovedDetector, covers_evidence
from redflag_sim.world.core import WorldInvariantError
from redflag_sim.world.export import COLUMNS, _check_no_leak
from redflag_sim.world.measure import read_csv

BACKGROUND = "background"
#: Background customers in each investigator cut: between these, inclusive.
CUT_SAMPLE = (5, 10)
#: Each table's ID column and the foreign keys that must resolve: (column, table).
KEYS = {"customers": "customer_id", "accounts": "account_id", "transactions": "txn_id", "branches": "branch_id"}
FOREIGN = {
    "accounts": (("customer_id", "customers"), ("branch_id", "branches")),
    "transactions": (("account_id", "accounts"), ("branch_id", "branches")),
}


class CombineError(RuntimeError):
    """The sources can't be combined: an ID collision, a dangling key, mismatched branches or a leak."""


@dataclass(frozen=True)
class Source:
    """One world to combine: an accepted episode (by episode id) or the background."""

    name: str
    world_dir: Path


@dataclass(frozen=True)
class Combined:
    observable_dir: Path
    #: customer id -> source name (episode id or ``BACKGROUND``).
    owner: dict[str, str]
    #: account id -> customer id, and txn id -> account id, over the combined data.
    account_customer: dict[str, str]
    txn_account: dict[str, str]
    #: Evidence rows: (episode id, txn id, tag).
    evidence: tuple[tuple[str, str, str], ...] = ()
    #: customer id -> true profile, merged from every source that has one (answer key only).
    true_profiles: dict[str, dict] = field(default_factory=dict)

    def customers_of(self, source: str) -> list[str]:
        return sorted(c for c, s in self.owner.items() if s == source)


def _write(path: Path, columns: Sequence[str], rows: Iterable[Mapping[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows([[row[c] for c in columns] for row in rows])


def write_tables(out_dir: Path, tables: Mapping[str, Sequence[Mapping[str, str]]]) -> Path:
    """Write the observable tables with ``export.COLUMNS`` headers; returns ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for table, columns in COLUMNS.items():
        _write(out_dir / f"{table}.csv", columns, tables[table])
    return out_dir


def read_tables(observable_dir: Path) -> dict[str, list[dict[str, str]]]:
    return {table: read_csv(observable_dir / f"{table}.csv") for table in COLUMNS}


def combine(sources: Sequence[Source], out_dir: Path, *, tags: Iterable[str] = ()) -> Combined:
    """Union the sources' observable tables into ``out_dir/observable``.

    ``tags`` are the run's red flag ids (every approved card); none may appear in an
    observable value, nor may its plain-language name, any evidence tag a source recorded,
    or any source's pinned profile id.
    """
    if not sources:
        raise CombineError("nothing to combine")
    names = [s.name for s in sources]
    if len(set(names)) != len(names):
        raise CombineError(f"duplicate source names: {names}")
    tables: dict[str, list[dict[str, str]]] = {t: [] for t in COLUMNS}
    seen: dict[str, dict[str, str]] = {t: {} for t in COLUMNS if t != "branches"}
    branches: list[dict[str, str]] | None = None
    owner: dict[str, str] = {}
    evidence: list[tuple[str, str, str]] = []
    true_profiles: dict[str, dict] = {}
    leak_tags = set(tags)
    private: set[str] = set()  # every pinned profile id: never in an observable value
    for source in sources:
        own = read_tables(source.world_dir / "observable")
        if branches is None:
            branches = own["branches"]
        elif own["branches"] != branches:
            raise CombineError(f"{source.name} has a different branch table (every world in a run must use "
                               "the run's branch seed)")
        for table, key in KEYS.items():
            if table == "branches":
                continue
            for row in own[table]:
                ident = row[key]
                if ident in seen[table]:
                    raise CombineError(f"ID collision: {key} {ident} is in both {seen[table][ident]} and "
                                       f"{source.name}")
                seen[table][ident] = source.name
                tables[table].append(row)
        for row in own["customers"]:
            owner[row["customer_id"]] = source.name
        answer = source.world_dir / "answer" / "evidence.csv"
        for row in read_csv(answer) if answer.is_file() else []:
            evidence.append((source.name, row["txn_id"], row["tag"]))
            leak_tags.add(row["tag"])
        profiles = source.world_dir / "answer" / "true_profiles.json"
        if profiles.is_file():
            customers = {row["customer_id"] for row in own["customers"]}
            for cid, profile in json.loads(profiles.read_text(encoding="utf-8")).items():
                if cid not in customers:
                    raise CombineError(f"{source.name} has a true profile for {cid}, which is not one of its customers")
                true_profiles[cid] = profile
                private.add(str(profile.get("profile_id", "")))
    assert branches is not None
    tables["branches"] = branches
    # Sorted by ID, so row position says nothing about which customers are an episode's subjects.
    tables["customers"].sort(key=lambda r: r["customer_id"])
    tables["accounts"].sort(key=lambda r: r["account_id"])
    tables["transactions"].sort(key=lambda r: (r["ts"], r["txn_id"]))
    _check_keys(tables)
    try:
        _check_no_leak({t: [[r[c] for c in COLUMNS[t]] for r in rows] for t, rows in tables.items()}, leak_tags,
                       private=private)
    except WorldInvariantError as exc:
        raise CombineError(str(exc)) from None
    observable = out_dir / "observable"
    if observable.exists():
        shutil.rmtree(observable)
    write_tables(observable, tables)
    return Combined(
        observable_dir=observable,
        owner=owner,
        account_customer={a["account_id"]: a["customer_id"] for a in tables["accounts"]},
        txn_account={t["txn_id"]: t["account_id"] for t in tables["transactions"]},
        evidence=tuple(evidence),
        true_profiles=dict(sorted(true_profiles.items())),
    )


def _check_keys(tables: Mapping[str, Sequence[Mapping[str, str]]]) -> None:
    ids = {t: {r[KEYS[t]] for r in rows} for t, rows in tables.items()}
    for table, keys in FOREIGN.items():
        for row in tables[table]:
            for column, target in keys:
                value = row[column]
                if value and value not in ids[target]:
                    raise CombineError(f"{table}.csv row {row[KEYS[table]]}: {column} {value} is not in "
                                       f"{target}.csv")


# ------------------------------------------------------------------------------ cuts
def background_sample(background: Sequence[str], seed: int, bounds: tuple[int, int] = CUT_SAMPLE) -> list[str]:
    """A deterministic sample of background customer ids (sorted), sized within ``bounds``."""
    pool = sorted(background)
    rng = np.random.default_rng(seed)
    n = min(len(pool), int(rng.integers(bounds[0], bounds[1] + 1)))
    return sorted(str(c) for c in rng.choice(pool, size=n, replace=False)) if n else []


def cut(combined: Combined, customer_ids: Iterable[str], out_dir: Path) -> Path:
    """The combined tables restricted to ``customer_ids`` (all branches kept); returns the observable dir."""
    keep = set(customer_ids)
    tables = read_tables(combined.observable_dir)
    accounts = [a for a in tables["accounts"] if a["customer_id"] in keep]
    account_ids = {a["account_id"] for a in accounts}
    out = {
        "customers": [c for c in tables["customers"] if c["customer_id"] in keep],
        "accounts": accounts,
        "transactions": [t for t in tables["transactions"] if t["account_id"] in account_ids],
        "branches": tables["branches"],
    }
    observable = out_dir / "observable"
    if observable.exists():
        shutil.rmtree(observable)
    return write_tables(observable, out)


# ----------------------------------------------------------------------- final check
@dataclass(frozen=True)
class Expected:
    """What the final check expects of one episode: its labels' evidence and its masked flags."""

    episode_id: str
    #: flag id -> tagged evidence txn ids, for each accepted label.
    labels: dict[str, tuple[str, ...]]
    masked: tuple[str, ...] = ()


@dataclass(frozen=True)
class CheckResult:
    where: str
    problems: tuple[str, ...] = ()
    #: flag id -> number of hits, for the report.
    hits: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.problems


def _sources(hit: Hit, combined: Combined) -> set[str]:
    customers = set(hit.customer_ids)
    customers |= {combined.account_customer[a] for a in hit.account_ids if a in combined.account_customer}
    for txn in hit.txn_ids:
        account = combined.txn_account.get(txn)
        if account in combined.account_customer:
            customers.add(combined.account_customer[account])
    return {combined.owner.get(c, BACKGROUND) for c in customers}


def check_dataset(
    observable_dir: Path,
    where: str,
    approved: Sequence[ApprovedDetector],
    expected: Sequence[Expected],
    combined: Combined,
    work_dir: Path,
) -> CheckResult:
    """Run every approved detector on one dataset and compare its hits with ``expected``."""
    by_episode = {e.episode_id: e for e in expected}
    problems: list[str] = []
    counts: dict[str, int] = {}
    for det in approved:
        flag = det.flag_id
        result = run_detector(det.detector, observable_dir, flag_id=flag, scratch_dir=work_dir / flag)
        if not result.ok:
            problems.append(f"{where}: the {flag} detector could not run: {result.error}")
            continue
        counts[flag] = len(result.hits)
        cited: dict[str, set[str]] = {}
        for hit in result.hits:
            sources = _sources(hit, combined)
            episodes = sorted(s for s in sources if s != BACKGROUND)
            if BACKGROUND in sources:
                problems.append(f"{where}: new hit: {flag} fires on background customers"
                                + (f" together with {', '.join(episodes)}" if episodes else ""))
            elif len(episodes) > 1:
                problems.append(f"{where}: interference: one {flag} hit spans episodes {', '.join(episodes)}")
            elif not episodes:
                problems.append(f"{where}: new hit: {flag} fires on rows no source owns")
            else:
                ep = by_episode.get(episodes[0])
                if ep is None or (flag not in ep.labels and flag not in ep.masked):
                    problems.append(f"{where}: new hit: {flag} fires on {episodes[0]}, which has no such label")
                else:
                    cited.setdefault(episodes[0], set()).update(hit.txn_ids)
        for ep in expected:
            tagged = ep.labels.get(flag)
            if tagged and not covers_evidence(set(tagged), cited.get(ep.episode_id, set())):
                problems.append(f"{where}: lost hit: {flag} no longer fires on all of {ep.episode_id}'s evidence")
    return CheckResult(where, tuple(problems), counts)


def final_check(
    combined: Combined,
    cuts: Mapping[str, Path],
    approved: Sequence[ApprovedDetector],
    expected: Sequence[Expected],
    work_dir: Path,
) -> list[CheckResult]:
    """The combined data first, then each episode's cut (with only that episode's expectations)."""
    by_episode = {e.episode_id: e for e in expected}
    results = [check_dataset(combined.observable_dir, "combined data", approved, expected, combined,
                             work_dir / "combined")]
    for episode_id, observable in sorted(cuts.items()):
        mine = [by_episode[episode_id]] if episode_id in by_episode else []
        results.append(check_dataset(observable, f"investigator cut {episode_id}", approved, mine, combined,
                                     work_dir / episode_id))
    return results
