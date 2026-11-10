"""Run a detector (``.sql`` or ``.py``) in the sandbox against exported observable CSVs."""

from __future__ import annotations

import csv
import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from redflag_sim.detect.hit import Hit, HitValidationError, to_hit
from redflag_sim.sandbox import DETECTOR_IMPORTS, run_script
from redflag_sim.world.export import COLUMNS, DUCKDB_TYPES

_DRIVER = Path(__file__).with_name("_driver.py")
DEFAULT_TIMEOUT = 60.0


@dataclass(frozen=True)
class DetectorResult:
    ok: bool
    error: str = ""
    hits: tuple[Hit, ...] = field(default_factory=tuple)
    #: Whether the hits' txn_ids include every evidence txn_id (None when no evidence was given).
    covers_evidence: bool | None = None
    stderr: str = ""

    @property
    def fired(self) -> bool:
        return bool(self.hits)


def table_types() -> dict[str, dict[str, str]]:
    """Explicit DuckDB types for every observable column (VARCHAR unless typed)."""
    return {
        table: {col: DUCKDB_TYPES[table].get(col, "VARCHAR") for col in columns}
        for table, columns in COLUMNS.items()
    }


def _known_txn_ids(observable_dir: Path) -> set[str]:
    with (observable_dir / "transactions.csv").open(newline="", encoding="utf-8") as handle:
        return {row["txn_id"] for row in csv.DictReader(handle)}


def run_detector(
    detector: Path | str,
    observable_dir: Path | str,
    *,
    flag_id: str,
    evidence_txn_ids: list[str] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    scratch_dir: Path | None = None,
) -> DetectorResult:
    """Run one detector on one exported world; ``fired`` means at least one valid hit."""
    detector = Path(detector)
    observable_dir = Path(observable_dir)
    kind = {".sql": "sql", ".py": "py"}.get(detector.suffix)
    if kind is None:
        raise ValueError(f"detector suffix must be .sql or .py, got {detector.name}")

    if scratch_dir is not None:
        scratch_dir.mkdir(parents=True, exist_ok=True)
    # Temporary; removed below. ``scratch_dir`` keeps it inside a sandboxed author's workspace.
    root = Path(tempfile.mkdtemp(prefix="redflag-detect-", dir=scratch_dir))
    try:
        config = root / "detector_config.json"
        config.write_text(json.dumps({"kind": kind, "tables": table_types()}))
        result = run_script(
            _DRIVER,
            inputs={f"{t}.csv": observable_dir / f"{t}.csv" for t in COLUMNS},
            files={f"detector.{kind}": detector, "detector_config.json": config},
            allowed_imports=DETECTOR_IMPORTS | {"detector"},
            timeout=timeout,
            root=root / "sandbox",
        )
        if not result.ok:
            return DetectorResult(ok=False, error=result.error, stderr=result.stderr)
        if "hits.json" not in result.outputs:
            return DetectorResult(ok=False, error="the detector exited without returning rows")
        rows = json.loads(result.outputs["hits.json"].read_text())
    finally:
        shutil.rmtree(root, ignore_errors=True)

    try:
        known = _known_txn_ids(observable_dir)
        hits = tuple(to_hit(i, row, flag_id, known) for i, row in enumerate(rows))
    except HitValidationError as exc:
        return DetectorResult(ok=False, error=str(exc))

    covers = None
    if evidence_txn_ids is not None:
        cited = {t for hit in hits for t in hit.txn_ids}
        covers = bool(hits) and set(evidence_txn_ids) <= cited
    return DetectorResult(ok=True, hits=hits, covers_evidence=covers)
