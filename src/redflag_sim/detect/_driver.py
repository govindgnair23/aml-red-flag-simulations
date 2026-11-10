"""Runs inside the sandbox: load the observable CSVs into DuckDB, run the detector, dump rows."""

import json
from pathlib import Path

import duckdb

config = json.loads(Path("detector_config.json").read_text())
con = duckdb.connect()
for table, types in config["tables"].items():
    columns = ", ".join(f"'{name}': '{kind}'" for name, kind in types.items())
    con.execute(
        f"CREATE TABLE {table} AS SELECT * FROM read_csv('inputs/{table}.csv', "
        f"header=true, columns={{{columns}}})"
    )
con.execute("SET enable_external_access = false")
con.execute("SET lock_configuration = true")

if config["kind"] == "sql":
    cursor = con.execute(Path("detector.sql").read_text())
    names = [d[0] for d in cursor.description]
    rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
else:
    import detector

    rows = detector.detect(con)
    if not isinstance(rows, list):
        raise TypeError(f"detect(con) must return a list of dicts, got {type(rows).__name__}")

Path("out/hits.json").write_text(json.dumps(rows, default=str))
