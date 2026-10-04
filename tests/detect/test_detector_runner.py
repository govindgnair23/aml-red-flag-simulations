from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.detect import run_detector
from redflag_sim.world import Fixed, Uniform, World
from redflag_sim.world.export import export
from redflag_sim.world.rules import CashDeposits

STRUCTURING_SQL = """
WITH d AS (
    SELECT t.txn_id, t.account_id, a.customer_id, t.ts
    FROM transactions t JOIN accounts a USING (account_id)
    WHERE t.code = 'CASH_DEPOSIT' AND t.amount >= 8000 AND t.amount < 10000
), w AS (
    SELECT d1.customer_id, d1.ts AS window_start, max(d2.ts) AS window_end,
           list(d2.txn_id ORDER BY d2.ts) AS txn_ids,
           list(DISTINCT d2.account_id) AS account_ids, count(*) AS n
    FROM d d1 JOIN d d2
      ON d1.customer_id = d2.customer_id AND d2.ts >= d1.ts AND d2.ts < d1.ts + INTERVAL 5 DAY
    GROUP BY d1.customer_id, d1.ts
)
SELECT [customer_id] AS customer_ids, account_ids, txn_ids, window_start, window_end,
       n || ' cash deposits of 8000-9999.99 within 5 days' AS explanation
FROM w WHERE n >= 3
"""


def _episode(tmp_path: Path, count: int):
    world = World(seed=77)
    customer = world.add_customer(occupation="nurse", onboarded="2025-01-01")
    world.open_account(customer, opened="2025-01-01", opening_balance=1_000)
    world.apply_normal_model(customer, start="2025-03-01", end="2025-05-31")
    world.intervene(
        customer,
        window=("2025-05-05", "2025-05-09"),
        replace="cash_deposits",
        rule=CashDeposits(count=count, amount=Uniform(9_000, 9_900)),
        evidence="rf_cash_structuring",
    )
    paths = export(world, tmp_path / "episode")
    evidence = [t.txn_id for t in world.ledger if t.evidence]
    return paths.observable_dir, evidence


def _detector(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source)
    return path


def test_sql_detector_fires_on_positive_and_covers_evidence(tmp_path: Path) -> None:
    observable, evidence = _episode(tmp_path, count=4)
    detector = _detector(tmp_path, "detector.sql", STRUCTURING_SQL)

    result = run_detector(detector, observable, flag_id="rf_cash_structuring", evidence_txn_ids=evidence)

    assert result.ok, result.error
    assert result.fired
    assert result.covers_evidence
    hit = result.hits[0]
    assert hit.flag_id == "rf_cash_structuring"
    assert len(hit.customer_ids) == 1
    assert hit.window_start <= hit.window_end


def test_sql_detector_silent_on_two_deposit_world(tmp_path: Path) -> None:
    observable, evidence = _episode(tmp_path, count=2)
    detector = _detector(tmp_path, "detector.sql", STRUCTURING_SQL)

    result = run_detector(detector, observable, flag_id="rf_cash_structuring", evidence_txn_ids=evidence)

    assert result.ok, result.error
    assert not result.fired
    assert result.covers_evidence is False


def _row_sql(txn_ids: str) -> str:
    return (
        f"SELECT ['x'] AS customer_ids, ['y'] AS account_ids, {txn_ids} AS txn_ids, "
        "TIMESTAMP '2025-01-01' AS window_start, TIMESTAMP '2025-01-02' AS window_end, "
        "'e' AS explanation"
    )


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT 1 AS foo", "missing column"),
        (_row_sql("'abc'"), "txn_ids"),
        (_row_sql("['NOPE']"), "unknown txn_id"),
        (_row_sql("[]::VARCHAR[]"), "empty"),
        (
            _row_sql("[(SELECT min(txn_id) FROM transactions)]").replace(
                "TIMESTAMP '2025-01-02' AS window_end", "TIMESTAMP '2024-01-02' AS window_end"
            ),
            "before window_start",
        ),
    ],
)
def test_malformed_rows_give_clear_error(tmp_path: Path, sql: str, message: str) -> None:
    observable, _ = _episode(tmp_path, count=4)
    detector = _detector(tmp_path, "detector.sql", sql)

    result = run_detector(detector, observable, flag_id="rf_x")

    assert not result.ok
    assert message in result.error


def test_sql_syntax_error_is_reported(tmp_path: Path) -> None:
    observable, _ = _episode(tmp_path, count=4)
    detector = _detector(tmp_path, "detector.sql", "SELEC nonsense")

    result = run_detector(detector, observable, flag_id="rf_x")

    assert not result.ok
    assert "syntax" in result.error.lower() or "parser" in result.error.lower()


def test_python_detector_with_networkx(tmp_path: Path) -> None:
    observable, evidence = _episode(tmp_path, count=4)
    source = '''
import networkx as nx


def detect(con):
    rows = con.execute(
        "SELECT t.txn_id, t.account_id, a.customer_id, t.ts FROM transactions t "
        "JOIN accounts a USING (account_id) WHERE t.code = 'CASH_DEPOSIT' AND t.amount >= 8000"
    ).fetchall()
    graph = nx.Graph()
    for txn_id, account_id, customer_id, ts in rows:
        graph.add_edge(customer_id, account_id)
    if len(rows) < 3:
        return []
    return [{
        "customer_ids": sorted({r[2] for r in rows}),
        "account_ids": sorted({r[1] for r in rows}),
        "txn_ids": [r[0] for r in rows],
        "window_start": min(r[3] for r in rows),
        "window_end": max(r[3] for r in rows),
        "explanation": f"{graph.number_of_edges()} customer-account links",
    }]
'''
    detector = _detector(tmp_path, "detector.py", source)

    result = run_detector(detector, observable, flag_id="rf_cash_structuring", evidence_txn_ids=evidence)

    assert result.ok, result.error
    assert result.fired
    assert result.covers_evidence


def test_python_detector_cannot_import_world_core_or_os(tmp_path: Path) -> None:
    observable, _ = _episode(tmp_path, count=4)
    detector = _detector(tmp_path, "detector.py", "import os\n\ndef detect(con):\n    return []\n")

    result = run_detector(detector, observable, flag_id="rf_x")

    assert not result.ok
    assert "not allowed in the sandbox" in result.error


def test_detector_sees_only_observable_tables(tmp_path: Path) -> None:
    observable, _ = _episode(tmp_path, count=4)
    evidence_file = (observable.parent / "answer" / "evidence.csv").resolve()
    assert evidence_file.exists()
    detector = _detector(tmp_path, "detector.sql", f"SELECT * FROM read_csv('{evidence_file}')")

    result = run_detector(detector, observable, flag_id="rf_x")

    assert not result.ok
    assert "disabled" in result.error.lower() or "permission" in result.error.lower()


def test_unknown_detector_suffix_rejected(tmp_path: Path) -> None:
    observable, _ = _episode(tmp_path, count=4)
    detector = _detector(tmp_path, "detector.rb", "")

    with pytest.raises(ValueError, match="suffix"):
        run_detector(detector, observable, flag_id="rf_x")


def test_fixed_amount_world_has_branch_table(tmp_path: Path) -> None:
    world = World(seed=1)
    c = world.add_customer(occupation="x", onboarded="2025-01-01")
    world.open_account(c, opened="2025-01-01")
    world.intervene(c, window=("2025-02-03", "2025-02-05"), rule=CashDeposits(count=1, amount=Fixed(50)))
    observable = export(world, tmp_path / "e").observable_dir
    sql = (
        "SELECT [a.customer_id] AS customer_ids, [a.account_id] AS account_ids, [t.txn_id] AS txn_ids, "
        "t.ts AS window_start, t.ts AS window_end, b.state AS explanation "
        "FROM transactions t JOIN accounts a USING (account_id) JOIN branches b ON b.branch_id = t.branch_id"
    )

    result = run_detector(_detector(tmp_path, "detector.sql", sql), observable, flag_id="rf_x")

    assert result.ok, result.error
    assert len(result.hits[0].explanation) == 2


def test_partial_evidence_coverage_is_reported(tmp_path: Path) -> None:
    observable, evidence = _episode(tmp_path, count=4)
    sql = STRUCTURING_SQL.replace("list(d2.txn_id ORDER BY d2.ts) AS txn_ids", "[min(d2.txn_id)] AS txn_ids")

    result = run_detector(_detector(tmp_path, "detector.sql", sql), observable, flag_id="rf_x", evidence_txn_ids=evidence)

    assert result.ok, result.error
    assert result.fired
    assert result.covers_evidence is False


def test_python_detector_must_return_a_list(tmp_path: Path) -> None:
    observable, _ = _episode(tmp_path, count=4)
    detector = _detector(tmp_path, "detector.py", "def detect(con):\n    return {}\n")

    result = run_detector(detector, observable, flag_id="rf_x")

    assert not result.ok
    assert "list of dicts" in result.error


def test_python_detector_cannot_import_world_core(tmp_path: Path) -> None:
    observable, _ = _episode(tmp_path, count=4)
    source = "from redflag_sim.world import World\n\ndef detect(con):\n    return []\n"

    result = run_detector(_detector(tmp_path, "detector.py", source), observable, flag_id="rf_x")

    assert not result.ok
    assert "not allowed in the sandbox" in result.error
