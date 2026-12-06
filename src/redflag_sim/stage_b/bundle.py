"""The run bundle (format version 1).

Layout::

    observable/            customers, accounts, transactions, branches CSVs + data_dictionary.md
                           (the only folder that goes to the monitoring system)
    investigator/<episode_id>/   the same tables cut to the episode plus a background sample,
                           and candidates.md (plain meanings of every approved card)
    answer/                ground_truth.csv and HOW_TO_EVALUATE.md (for people scoring their own system),
                           answer_key.csv, masked.csv, episodes.csv, evidence.csv, candidates.csv,
                           institution.json, true_profiles.json (runs with segments: every
                           customer's true profile) (never shared with the system under test)
    scripts/<episode_id>.py      each episode's script (its seed is in answer/episodes.csv), and
                           ``<episode_id>.profiles.json``, the slot profiles it was built with
                           (runs with segments; replay with ``run_build(..., profiles=...)``)
    manifest.json          format version, spec, cards, package version, institution, profile set
    report.md              written by the pipeline

The data dictionary is generated from ``export.COLUMNS``. Candidate ids (``C01``...) are
drawn per run from its seed, so they say nothing about the answer key.
"""

from __future__ import annotations

import csv
import json
import shutil
from collections.abc import Mapping, Sequence
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from redflag_sim.segments import activity
from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.stage_b.accept import ApprovedDetector
from redflag_sim.stage_b.ground_truth import write_ground_truth
from redflag_sim.stage_b.spec import RunSpec
from redflag_sim.world.export import COLUMNS, write_institution_record
from redflag_sim.world.institution import Profile

if TYPE_CHECKING:
    from redflag_sim.stage_b.combine import Combined
    from redflag_sim.stage_b.pipeline import SlotRecord

FORMAT_VERSION = 1
PACKAGE = "red-flag-simulations"
#: The profile-driven populations of the type coverage plan are not built yet.
PROFILE_SET_STATUS = "not used: background customers come from the default provider"
SEGMENTS_STATUS = "not used: ordinary customers come from the run's segment templates (see segments)"

DESCRIPTIONS: dict[str, dict[str, str]] = {
    "customers": {
        "customer_id": "Opaque customer identifier.",
        "type": "individual or business.",
        "name": "Customer name (synthetic).",
        "occupation_or_industry": "Occupation (individuals) or industry (businesses).",
        "onboarded_date": "Date the customer relationship began.",
        "country": "Country of residence or incorporation (ISO code).",
        "expected_monthly_volume": "Expected monthly activity declared at onboarding, in dollars (may be blank).",
    },
    "accounts": {
        "account_id": "Opaque account identifier.",
        "customer_id": "Owner (customers.customer_id).",
        "product": "Account product, e.g. checking or business_checking.",
        "opened_date": "Date the account was opened.",
        "opening_balance": "Balance on the opening date, in dollars.",
        "currency": "Account currency (ISO code).",
        "branch_id": "Home branch (branches.branch_id).",
    },
    "transactions": {
        "txn_id": "Opaque transaction identifier.",
        "account_id": "Account posted to (accounts.account_id).",
        "ts": "Posting date and time (local, YYYY-MM-DD HH:MM:SS).",
        "direction": "credit (money in) or debit (money out).",
        "amount": "Amount in dollars, always positive.",
        "currency": "Transaction currency (ISO code).",
        "code": "Transaction type, e.g. CASH_DEPOSIT, WIRE_OUT, ATM_WITHDRAWAL.",
        "channel": "Channel, e.g. branch, atm, online, card.",
        "counterparty_name": "The other party, where known.",
        "counterparty_account": "The other party's account, where known.",
        "counterparty_country": "The other party's country (ISO code), where known.",
        "branch_id": "Branch where the transaction happened, for branch and ATM activity.",
        "memo": "Free-text memo.",
    },
    "branches": {
        "branch_id": "Opaque branch identifier.",
        "city": "Branch city.",
        "state": "Branch state.",
        "country": "Branch country (ISO code).",
    },
}

ANSWER_KEY_COLUMNS = ("episode_id", "flag_id", "card_version", "detector_sha256", "evidence_txn_ids", "account_ids",
                      "customer_ids", "window_start", "window_end", "variation_settings", "evidence_jaccard")
MASKED_COLUMNS = ("episode_id", "flag_id", "reason")
EPISODE_COLUMNS = ("episode_id", "customer_ids", "arrangement", "timing", "script", "seed", "branch_seed")
EVIDENCE_COLUMNS = ("episode_id", "txn_id", "tag")
CANDIDATE_COLUMNS = ("candidate_id", "flag_id")


def package_version() -> str:
    try:
        return metadata.version(PACKAGE)
    except metadata.PackageNotFoundError:
        return "unknown"


def manifest(
    spec: RunSpec,
    approved: Sequence[ApprovedDetector],
    profile: Profile,
    *,
    status: str,
    model: str = "",
    backend: str = "",
    branch_seed: int = 0,
    background_seed: int = 0,
    segments: Sequence[SegmentTemplate] = (),
) -> dict[str, Any]:
    from redflag_sim.stage_b.pipeline import card_record

    out: dict[str, Any] = {
        "format_version": FORMAT_VERSION,
        "status": status,
        "run_spec": spec.to_dict(),
        "cards": [card_record(d) for d in approved],
        "package_version": package_version(),
        "institution": {"version": profile.version, "sha256": profile.sha256()},
        "profile_set": {"sha256": None, "status": PROFILE_SET_STATUS},
        "model": model,
        "backend": backend,
        "branch_seed": branch_seed,
        "background": {"seed": background_seed, "size": spec.background_size},
    }
    if segments:  # only runs with segments, so other manifests keep their form
        out["segments"] = [{"segment_id": t.segment_id, "version": t.version, "sha256": t.sha256()}
                           for t in sorted(segments, key=lambda t: t.segment_id)]
        out["generation_rules_version"] = activity.GENERATION_RULES_VERSION  # pinned by the run
        out["profile_set"] = {"sha256": None, "status": SEGMENTS_STATUS}
    return out


def data_dictionary() -> str:
    lines = ["# Data dictionary", "",
             "Four tables. IDs are opaque; every foreign key resolves within the same folder.", ""]
    for table, columns in COLUMNS.items():
        lines += [f"## {table}.csv", "", "| Column | Meaning |", "|---|---|"]
        lines += [f"| `{c}` | {DESCRIPTIONS[table][c]} |" for c in columns]
        lines.append("")
    return "\n".join(lines)


def candidate_ids(approved: Sequence[ApprovedDetector], seed: int) -> dict[str, str]:
    """flag id -> ``C01``..., in an order drawn from the run seed."""
    flags = sorted(d.flag_id for d in approved)
    order = np.random.default_rng(seed).permutation(len(flags))
    return {flags[int(j)]: f"C{i + 1:02d}" for i, j in enumerate(order)}


def candidates_md(approved: Sequence[ApprovedDetector], ids: Mapping[str, str]) -> str:
    by_id = {d.flag_id: d for d in approved}
    lines = ["# Candidate red flags", "",
             ("Name every candidate this customer activity shows (by candidate ID), with the transactions "
              "that show it. Some candidates are not present."), ""]
    for flag_id, cid in sorted(ids.items(), key=lambda item: item[1]):
        text = " ".join(by_id[flag_id].card.source.text.split())
        lines += [f"## {cid}", "", text, ""]
    return "\n".join(lines)


def _csv(path: Path, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def _ids(values: Sequence[str]) -> str:
    return ";".join(values)


def _copy_tables(source: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for table in COLUMNS:
        shutil.copyfile(source / f"{table}.csv", target / f"{table}.csv")


def write_bundle(
    out_dir: Path,
    *,
    run_dir: Path,
    manifest: Mapping[str, Any],
    combined: Combined,
    cuts: Mapping[str, Path],
    records: Sequence[SlotRecord],
    approved: Sequence[ApprovedDetector],
    profile: Profile,
    seed: int,
) -> Path:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    _copy_tables(combined.observable_dir, out_dir / "observable")
    (out_dir / "observable" / "data_dictionary.md").write_text(data_dictionary(), encoding="utf-8")
    ids = candidate_ids(approved, seed)
    candidates = candidates_md(approved, ids)
    for episode, observable in sorted(cuts.items()):
        folder = out_dir / "investigator" / episode
        _copy_tables(observable, folder)
        (folder / "candidates.md").write_text(candidates, encoding="utf-8")
    answer = out_dir / "answer"
    key, masked, episodes = [], [], []
    for r in records:
        for lab in r.labels:
            key.append([r.episode_id, lab["flag_id"], lab["card_version"], lab["detector_sha256"],
                        _ids(lab["evidence_txn_ids"]), _ids(lab["account_ids"]), _ids(lab["customer_ids"]),
                        lab["window_start"] or "", lab["window_end"] or "",
                        json.dumps(lab["variation_settings"], sort_keys=True), lab["evidence_jaccard"]])
        masked += [[r.episode_id, m["flag_id"], m["reason"]] for m in r.masked]
        script = f"scripts/{r.episode_id}.py"
        (out_dir / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run_dir / "slots" / r.slot.slot_id / str(r.script), out_dir / script)
        if r.slot.profiles:
            (out_dir / "scripts" / f"{r.episode_id}.profiles.json").write_text(
                json.dumps([dict(p) for p in r.slot.profiles], indent=2, sort_keys=True), encoding="utf-8")
        episodes.append([r.episode_id, _ids(combined.customers_of(r.episode_id)), r.slot.arrangement, r.slot.timing,
                         script, r.slot.seed, r.slot.branch_seed])
    _csv(answer / "answer_key.csv", ANSWER_KEY_COLUMNS, key)
    _csv(answer / "masked.csv", MASKED_COLUMNS, masked)
    _csv(answer / "episodes.csv", EPISODE_COLUMNS, episodes)
    _csv(answer / "evidence.csv", EVIDENCE_COLUMNS, [list(row) for row in combined.evidence])
    _csv(answer / "candidates.csv", CANDIDATE_COLUMNS, sorted(([c, f] for f, c in ids.items())))
    write_ground_truth(answer, records, combined, approved, ids)
    write_institution_record(profile, answer)
    if combined.true_profiles:
        (answer / "true_profiles.json").write_text(json.dumps(combined.true_profiles, indent=2, sort_keys=True),
                                                   encoding="utf-8")
    (out_dir / "manifest.json").write_text(json.dumps(dict(manifest), indent=2, sort_keys=True), encoding="utf-8")
    return out_dir
