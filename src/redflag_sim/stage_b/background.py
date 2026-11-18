"""Background customers: ordinary activity around the episodes (R45 protocol).

A **background provider** adds customers with everyday activity only (no interventions,
no evidence) to a world. Stage B builds one background world per run, in this trusted
process, under the run's institution profile and branch seed, so its branch table is the
episodes' branch table. Stage A's detector smoke tests (``stage_a.tools.background_worlds``)
use the same provider.

The type coverage plan plugs profile-driven populations in behind ``BackgroundProvider``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Protocol

from redflag_sim.world import World
from redflag_sim.world.export import export
from redflag_sim.world.institution import Profile

RETAIL_OCCUPATIONS = ("nurse", "teacher", "electrician", "accountant", "chef", "driver")
BUSINESSES = ("hardware store", "restaurant", "dental practice")
#: One business customer in this many (the rest are retail).
BUSINESS_EVERY = 3


class BackgroundProvider(Protocol):
    def populate(self, world: World, *, size: int, start: date, end: date) -> None:
        """Add ``size`` customers with ordinary activity from ``start`` to ``end`` to ``world``."""
        ...


@dataclass(frozen=True)
class DefaultBackground:
    """Retail customers plus small businesses (one in ``BUSINESS_EVERY``), retail first.

    ``onboard_days``/``open_days``: how long before ``start`` customers were onboarded and
    their accounts opened (retail; businesses a year earlier).
    """

    onboard_days: int = 31
    open_days: int = 30

    def populate(self, world: World, *, size: int, start: date, end: date) -> None:
        from redflag_sim.world.rules import DEFAULT_SMALL_BUSINESS_RULES

        n_business = size // BUSINESS_EVERY
        onboarded = start - timedelta(days=self.onboard_days)
        opened = start - timedelta(days=self.open_days)
        for i in range(size - n_business):
            customer = world.add_customer(occupation=RETAIL_OCCUPATIONS[i % len(RETAIL_OCCUPATIONS)],
                                          onboarded=onboarded)
            world.open_account(customer, opened=opened, opening_balance=2_500 + 500 * (i % 6))
            world.apply_normal_model(customer, start=start, end=end)
        for i in range(n_business):
            business = world.add_customer(occupation=BUSINESSES[i % len(BUSINESSES)],
                                          onboarded=onboarded - timedelta(days=214), type="business",
                                          segment="small_business")
            world.open_account(business, opened=opened - timedelta(days=213), opening_balance=40_000,
                               product="business_checking")
            world.apply_normal_model(business, start=start, end=end, rules=DEFAULT_SMALL_BUSINESS_RULES)


def build_background(
    out_dir: Path,
    *,
    seed: int,
    size: int,
    start: date,
    end: date,
    institution: Profile,
    branch_seed: int | None = None,
    provider: BackgroundProvider | None = None,
) -> Path:
    """Build and export one background world; returns its world directory (``observable/``, ``answer/``)."""
    world = World(seed=seed, branch_seed=branch_seed, institution=institution)
    (provider or DefaultBackground()).populate(world, size=size, start=start, end=end)
    export(world, out_dir)
    return out_dir
