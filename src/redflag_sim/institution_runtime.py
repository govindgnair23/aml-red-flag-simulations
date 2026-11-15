"""Parent-side institution profile: the one resolver, sandbox inputs and the re-check of exports.

The world core enforces the profile inside the sandbox, but model-written code runs there and
could switch it (``use_institution``), so the verdict never rests on the script's word (R73):
after every sandboxed build the parent re-checks the exported CSVs with the same rules.
"""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING

from redflag_sim.world.codes import BRANCH_CHANNELS, CODES
from redflag_sim.world.export import write_institution_record
from redflag_sim.world.institution import (
    CUSTOMER_TYPES,
    INSTITUTION_ERROR_PREFIX,
    Profile,
    ProfileError,
    daily_problems,
    load_profile,
    posting_problem,
)

if TYPE_CHECKING:
    from redflag_sim.app.store import AppPaths

#: Path of the profile YAML to build under (the app worker sets it to a per-job snapshot).
INSTITUTION_ENV = "REDFLAG_SIM_INSTITUTION"
#: The file name the drivers read inside the sandbox (``work/inputs/``).
INPUT_NAME = "institution.json"


def active_profile(paths: AppPaths | None = None) -> Profile:
    """The profile every build uses: ``REDFLAG_SIM_INSTITUTION`` if set, else the app's saved
    profile if there is one (``paths``, default the app home), else the default. A named or
    saved file that is missing or malformed raises ``ProfileError`` (builds fail closed)."""
    raw = os.environ.get(INSTITUTION_ENV, "").strip()
    if raw:
        path = Path(raw).expanduser()
        if not path.is_file():
            raise ProfileError(f"{INSTITUTION_ENV} names {path}, which is missing")
        return load_profile(path)
    from redflag_sim.app.store import AppPaths

    saved = (paths or AppPaths.default()).institution
    if saved.is_file():
        return load_profile(saved)
    return Profile.default()


def sandbox_inputs(profile: Profile, tmp_dir: Path) -> dict[str, Path]:
    """Write the profile for the sandbox; pass the result as ``run_script(inputs=...)``."""
    path = Path(tmp_dir) / INPUT_NAME
    path.write_text(json.dumps(profile.to_dict(), sort_keys=True), encoding="utf-8")
    return {INPUT_NAME: path}


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def recheck(world_dir: Path, profile: Profile) -> list[str]:
    """Breaches of ``profile`` in an exported world's observable CSVs (empty when clean)."""
    obs = Path(world_dir) / "observable"
    problems: list[str] = []
    customer_type: dict[str, str] = {}
    for row in _rows(obs / "customers.csv"):
        ctype = row.get("type", "")
        if ctype not in CUSTOMER_TYPES:
            problems.append(f"{INSTITUTION_ERROR_PREFIX}customer {row.get('customer_id')} has type {ctype!r}; "
                            f"expected {' or '.join(CUSTOMER_TYPES)}")
        customer_type[row.get("customer_id", "")] = ctype
    account_type: dict[str, str] = {}
    for row in _rows(obs / "accounts.csv"):
        owner = row.get("customer_id", "")
        if owner not in customer_type:
            problems.append(f"{INSTITUTION_ERROR_PREFIX}account {row.get('account_id')} belongs to customer "
                            f"{owner}, who is not in customers.csv")
        account_type[row.get("account_id", "")] = customer_type.get(owner, "")
    daily = []
    for row in _rows(obs / "transactions.csv"):
        txn, code, account = row.get("txn_id"), row.get("code", ""), row.get("account_id", "")
        if code not in CODES:
            problems.append(f"{INSTITUTION_ERROR_PREFIX}transaction {txn} has unknown code {code!r}")
            continue
        if account not in account_type:
            problems.append(f"{INSTITUTION_ERROR_PREFIX}transaction {txn} is on account {account}, "
                            "which is not in accounts.csv")
            continue
        try:
            amount = Decimal(row.get("amount", ""))
            ts = datetime.fromisoformat(row.get("ts", ""))
        except (InvalidOperation, ValueError):
            problems.append(f"{INSTITUTION_ERROR_PREFIX}transaction {txn} has an unreadable amount or time")
            continue
        ctype = account_type[account]
        problem = posting_problem(profile, code, amount, ts, ctype,
                                  branch_channel=CODES[code].channel in BRANCH_CHANNELS)
        if problem:
            problems.append(f"{problem} ({txn})")
        daily.append((ts, txn or "", (account, ctype, code, amount, ts.date())))
    daily.sort(key=lambda item: (item[0], item[1]))
    problems += daily_problems(profile, (item[2] for item in daily))
    return problems


def finish_build(world_dir: Path, profile: Profile) -> str:
    """Re-check a sandboxed build; on success record the profile with its answer files.

    Returns the first problem ("" when clean). The record the script wrote inside the
    sandbox is replaced, so ``answer/institution.json`` is the parent's word, not the script's.
    """
    problems = recheck(world_dir, profile)
    if problems:
        return problems[0]
    write_institution_record(profile, Path(world_dir) / "answer")
    return ""
