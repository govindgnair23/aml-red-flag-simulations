"""The built-in segments: today's two default behaviours as ready-made templates (R94a).

``retail_salaried`` and ``small_business`` follow ``DEFAULT_RETAIL_RULES`` and
``DEFAULT_SMALL_BUSINESS_RULES`` as far as the vocabulary allows. They are package data
(``builtin/*.yaml``), loaded and checked by ``SegmentTemplate.from_dict``. Like any template
they need one approval before a run uses them; Stage A keeps the default rules unchanged.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from redflag_sim.segments.template import SegmentTemplate, TemplateError

__all__ = ["BUILTIN", "BUILTIN_DIR", "load_builtins"]

BUILTIN_DIR = Path(__file__).resolve().parent / "builtin"


def load_builtins(directory: Path = BUILTIN_DIR) -> dict[str, SegmentTemplate]:
    """Every ``*.yaml`` template in ``directory`` by segment id, in id order."""
    out: dict[str, SegmentTemplate] = {}
    for path in sorted(directory.glob("*.yaml")):
        template = SegmentTemplate.from_dict(yaml.safe_load(path.read_text(encoding="utf-8")))
        if template.segment_id != path.stem:
            raise TemplateError(f"{path.name} holds segment {template.segment_id!r}; name the file after it")
        out[template.segment_id] = template
    return out


BUILTIN: dict[str, SegmentTemplate] = load_builtins()
