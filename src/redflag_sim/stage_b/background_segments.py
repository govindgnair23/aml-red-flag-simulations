"""A background drawn from segment templates (R91, R92a).

Each background customer gets a true profile drawn from a template and the everyday
activity that profile generates (``World.add_profiled_customer``). Nothing here depends on
a run's red flags or run id: with the same seed, templates and institution, the background
is byte-identical.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from redflag_sim.segments.template import SegmentTemplate
from redflag_sim.segments.truth import draw_true_profile
from redflag_sim.world import World

__all__ = ["SegmentBackground"]


@dataclass(frozen=True, init=False)
class SegmentBackground:
    """Customer ``i`` gets template ``i % len(templates)`` (templates sorted by segment id),
    its profile drawn under ``background/{segment_id}/{i}``, with history from ``start``."""

    templates: tuple[SegmentTemplate, ...]

    def __init__(self, templates: Sequence[SegmentTemplate]) -> None:
        if not templates:
            raise ValueError("a segment background needs at least one template")
        object.__setattr__(self, "templates",
                           tuple(sorted(templates, key=lambda t: (t.segment_id, t.version))))

    def populate(self, world: World, *, size: int, start: date, end: date) -> None:
        for i in range(size):
            template = self.templates[i % len(self.templates)]
            profile = draw_true_profile(world, template, f"background/{template.segment_id}/{i}")
            world.add_profiled_customer(profile, history_start=start, end=end)
