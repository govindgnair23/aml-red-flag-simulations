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

from redflag_sim.world import Uniform, World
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
    #: Draw each customer's onboarding date, opening date, balance and occupation (named draws),
    #: so background customers don't share one fingerprint. Stage A's fixed worlds keep it off.
    varied: bool = False

    def _dates(self, world: World, key: str, start: date, business: bool) -> tuple[date, date, float | None]:
        if not self.varied:
            onboarded = start - timedelta(days=self.onboard_days + (214 if business else 0))
            return onboarded, start - timedelta(days=self.open_days + (213 if business else 0)), None
        onboarded = start - timedelta(days=int(world.draw(f"{key}/onboard_days", Uniform(45, 1500))))
        opened = onboarded + timedelta(days=int(world.draw(f"{key}/open_after_days", Uniform(0, 21))))
        low, high = (25_000, 90_000) if business else (2_000, 9_000)
        return onboarded, opened, round(float(world.draw(f"{key}/opening_balance", Uniform(low, high))), 2)

    def _pick(self, world: World, key: str, options: tuple[str, ...], i: int) -> str:
        if not self.varied:
            return options[i % len(options)]
        return options[int(world.draw(f"{key}/kind", Uniform(0, len(options)))) % len(options)]

    def populate(self, world: World, *, size: int, start: date, end: date) -> None:
        from redflag_sim.world.rules import DEFAULT_SMALL_BUSINESS_RULES

        n_business = size // BUSINESS_EVERY
        for i in range(size - n_business):
            key = f"background/retail/{i}"
            onboarded, opened, balance = self._dates(world, key, start, business=False)
            customer = world.add_customer(occupation=self._pick(world, key, RETAIL_OCCUPATIONS, i),
                                          onboarded=onboarded)
            world.open_account(customer, opened=opened,
                               opening_balance=balance if balance is not None else 2_500 + 500 * (i % 6))
            world.apply_normal_model(customer, start=start, end=end)
        for i in range(n_business):
            key = f"background/business/{i}"
            onboarded, opened, balance = self._dates(world, key, start, business=True)
            business = world.add_customer(occupation=self._pick(world, key, BUSINESSES, i), onboarded=onboarded,
                                          type="business", segment="small_business")
            world.open_account(business, opened=opened, opening_balance=balance if balance is not None else 40_000,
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
    (provider or DefaultBackground(varied=True)).populate(world, size=size, start=start, end=end)
    export(world, out_dir)
    return out_dir
