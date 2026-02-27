from __future__ import annotations

from pathlib import Path

import pytest

from src.tools.io import read_contract, write_contract


def test_write_and_read_contract_roundtrip() -> None:
    path = "runtime/contracts/test-io/schema.json"
    payload = {"run_id": "test-io", "value": 7}

    written = write_contract(path, payload)

    assert Path(written).exists()
    assert read_contract(written) == payload


def test_write_contract_rejects_path_escape() -> None:
    with pytest.raises(ValueError):
        write_contract("../escape.json", {"unsafe": True})
