"""The three run downloads: what each zip holds, and that zipping is deterministic."""

from __future__ import annotations

import io
import os
import zipfile

import pytest

from redflag_sim.app.downloads import KINDS, download_filename, zip_folder

from .bundle_fakes import write_fake_bundle


def _names(data: bytes) -> list[str]:
    return zipfile.ZipFile(io.BytesIO(data)).namelist()


def test_the_monitoring_zip_holds_only_the_observable_folder(tmp_path):
    names = _names(zip_folder(write_fake_bundle(tmp_path / "bundle"), "monitoring"))
    assert names and all(n.startswith("observable/") for n in names)
    tables = [f"observable/{t}.csv" for t in ("customers", "accounts", "transactions", "branches")]
    assert sorted(names) == sorted([*tables, "observable/data_dictionary.md"])
    assert not any(n in names for n in ("manifest.json", "report.md"))


def test_the_investigator_zip_holds_only_the_investigator_folder(tmp_path):
    names = _names(zip_folder(write_fake_bundle(tmp_path / "bundle"), "investigator"))
    assert names == ["investigator/episode_001/candidates.md", "investigator/episode_001/customers.csv"]


def test_the_answer_zip_holds_the_answer_scripts_manifest_and_report(tmp_path):
    names = _names(zip_folder(write_fake_bundle(tmp_path / "bundle"), "answer"))
    for name in ("answer/ground_truth.csv", "answer/HOW_TO_EVALUATE.md", "manifest.json", "report.md",
                 "scripts/episode_001.py"):
        assert name in names
    assert not any(n.startswith(("observable/", "investigator/")) for n in names)


def test_zipping_twice_gives_identical_bytes(tmp_path):
    bundle = write_fake_bundle(tmp_path / "bundle")
    first = {kind: zip_folder(bundle, kind) for kind in KINDS}
    for path in bundle.rglob("*"):
        os.utime(path, (1_000_000_000, 1_000_000_000))
    assert {kind: zip_folder(bundle, kind) for kind in KINDS} == first


def test_an_unknown_kind_or_a_missing_folder_is_refused(tmp_path):
    bundle = write_fake_bundle(tmp_path / "bundle")
    with pytest.raises(ValueError):
        zip_folder(bundle, "everything")
    (bundle / "observable").rename(bundle / "elsewhere")
    with pytest.raises(FileNotFoundError):
        zip_folder(bundle, "monitoring")


def test_file_names_say_which_download_it_is_and_nothing_about_the_flags():
    assert download_filename("run_20261124T101500Z_ab12", "monitoring") == (
        "run_20261124T101500Z_ab12_monitoring_data.zip")
    assert "PRIVATE" in download_filename("run_x", "answer")
    assert "investigator" in download_filename("run_x", "investigator")
