from __future__ import annotations

import csv
import re
from pathlib import Path

import duckdb
import pytest

from redflag_sim.world import Uniform, World, WorldInvariantError
from redflag_sim.world.export import COLUMNS, export
from redflag_sim.world.rules import CashDeposits

TAG = "rf_cash_structuring"


def _world() -> World:
    world = World(seed=31)
    maria = world.add_customer(occupation="nurse", onboarded="2025-01-01", expected_monthly_volume=4_500)
    world.open_account(maria, opened="2025-01-01", opening_balance=2_000)
    world.apply_normal_model(maria, start="2025-03-01", end="2025-05-31")
    world.intervene(
        maria,
        window=("2025-05-05", "2025-05-09"),
        replace="cash_deposits",
        rule=CashDeposits(count=4, amount=Uniform(9_000, 9_900)),
        evidence=TAG,
    )
    return world


def test_writes_observable_tables_and_separate_evidence(tmp_path: Path) -> None:
    paths = export(_world(), tmp_path)

    assert sorted(p.name for p in paths.observable_dir.iterdir()) == [
        "accounts.csv", "branches.csv", "customers.csv", "transactions.csv",
    ]
    assert paths.evidence.parent != paths.observable_dir
    rows = list(csv.DictReader(paths.evidence.open()))
    assert len(rows) == 4
    assert {r["tag"] for r in rows} == {TAG}


def test_observable_files_leak_nothing(tmp_path: Path) -> None:
    world = _world()
    paths = export(world, tmp_path)

    for path in paths.observable_dir.iterdir():
        text = path.read_text().lower()
        assert "rf_" not in text
        assert "evidence" not in text
        assert "structuring" not in text
        # Internal handles and draw keys (c0/a0, c0/iv/...) never reach the output.
        assert not re.search(r"\bc\d+/", text)


def test_evidence_ids_match_observable_transactions(tmp_path: Path) -> None:
    paths = export(_world(), tmp_path)

    txn_ids = {r["txn_id"] for r in csv.DictReader((paths.observable_dir / "transactions.csv").open())}
    evidence_ids = {r["txn_id"] for r in csv.DictReader(paths.evidence.open())}
    assert evidence_ids <= txn_ids


def test_reexport_is_byte_identical(tmp_path: Path) -> None:
    first = export(_world(), tmp_path / "a")
    second = export(_world(), tmp_path / "b")

    for name in ("customers.csv", "accounts.csv", "transactions.csv", "branches.csv"):
        assert (first.observable_dir / name).read_bytes() == (second.observable_dir / name).read_bytes()
    assert first.evidence.read_bytes() == second.evidence.read_bytes()


def test_column_order_matches_contract(tmp_path: Path) -> None:
    paths = export(_world(), tmp_path)

    for table, columns in COLUMNS.items():
        header = (paths.observable_dir / f"{table}.csv").read_text().splitlines()[0]
        assert header.split(",") == list(columns)
    assert list(COLUMNS["transactions"]) == [
        "txn_id", "account_id", "ts", "direction", "amount", "currency", "code", "channel",
        "counterparty_name", "counterparty_account", "counterparty_country", "branch_id", "memo",
    ]


def test_architecture_doc_lists_the_same_columns() -> None:
    doc = (Path(__file__).resolve().parents[2] / "docs" / "architecture.md").read_text()
    for table, columns in COLUMNS.items():
        assert f"`{table}.csv`: {', '.join(columns)}" in doc


def test_memo_containing_evidence_tag_is_rejected(tmp_path: Path) -> None:
    world = _world()
    account = world.accounts[0]
    world.post(account, "credit", "P2P_IN", 5, "2025-04-02T12:00", memo="for rf_cash_structuring")

    with pytest.raises(WorldInvariantError, match="leak"):
        export(world, tmp_path)


def test_files_load_in_duckdb_with_expected_types(tmp_path: Path) -> None:
    paths = export(_world(), tmp_path)
    con = duckdb.connect()
    txns = paths.observable_dir / "transactions.csv"
    con.execute(f"CREATE TABLE t AS SELECT * FROM read_csv('{txns}', header=true)")
    types = dict(con.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_name='t'").fetchall())

    assert types["ts"] == "TIMESTAMP"
    assert types["amount"] in {"DOUBLE", "DECIMAL(18,3)"} or types["amount"].startswith("DECIMAL")
    assert con.execute("SELECT count(*) FROM t WHERE code = 'CASH_DEPOSIT' AND amount >= 9000").fetchone()[0] == 4


def test_export_records_the_profile_in_the_answer_files(tmp_path: Path) -> None:
    import json

    from redflag_sim.world.institution import Profile

    paths = export(_world(), tmp_path)
    record = json.loads((tmp_path / "answer" / "institution.json").read_text())
    default = Profile.default()
    assert record == {"version": default.version, "sha256": default.sha256(), "profile": default.to_dict()}
    for path in paths.observable_dir.iterdir():
        text = path.read_text()
        assert default.sha256() not in text
        assert "institution" not in text.lower()
