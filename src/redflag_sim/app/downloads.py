"""The three downloads of a finished run, built from its bundle (pure and deterministic).

- ``monitoring``: ``observable/`` only, for the transaction monitoring system under test.
- ``investigator``: ``investigator/`` only, for an investigator (person or AI) under test.
- ``answer``: ``answer/``, ``scripts/``, ``manifest.json`` and ``report.md``. The manifest
  names the targeted red flags, the scripts build them and the report describes them, so
  all three stay out of the other two zips. This one is never given to the system tested.

Entries are sorted, with a fixed timestamp and permissions, so the same bundle always
gives the same bytes.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

KINDS = ("monitoring", "investigator", "answer")
#: What each zip holds: folders (every file under them) and single files, relative to the bundle.
CONTENTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "monitoring": (("observable",), ()),
    "investigator": (("investigator",), ()),
    "answer": (("answer", "scripts"), ("manifest.json", "report.md")),
}
FILENAMES = {
    "monitoring": "{run_id}_monitoring_data.zip",
    "investigator": "{run_id}_investigator_pack.zip",
    "answer": "{run_id}_answer_key_PRIVATE.zip",
}
_EPOCH = (1980, 1, 1, 0, 0, 0)


def download_filename(run_id: str, kind: str) -> str:
    if kind not in FILENAMES:
        raise ValueError(f"unknown download {kind!r}")
    return FILENAMES[kind].format(run_id=run_id)


def _members(bundle_dir: Path, kind: str) -> list[tuple[str, Path]]:
    if kind not in CONTENTS:
        raise ValueError(f"unknown download {kind!r}")
    folders, files = CONTENTS[kind]
    out: list[tuple[str, Path]] = []
    for folder in folders:
        root = bundle_dir / folder
        if not root.is_dir():
            if kind == "answer" and folder == "scripts":
                continue  # a run with no accepted script still has its answer folder
            raise FileNotFoundError(f"the bundle has no {folder}/ folder: {bundle_dir}")
        out += [(p.relative_to(bundle_dir).as_posix(), p) for p in root.rglob("*") if p.is_file()]
    for name in files:
        path = bundle_dir / name
        if not path.is_file():
            raise FileNotFoundError(f"the bundle has no {name}: {bundle_dir}")
        out.append((name, path))
    return sorted(out)


def zip_folder(bundle_dir: Path, kind: str) -> bytes:
    """The ``kind`` zip of ``bundle_dir`` (see the module docstring for what each holds)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in _members(bundle_dir, kind):
            info = zipfile.ZipInfo(name, date_time=_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes())
    return buffer.getvalue()
