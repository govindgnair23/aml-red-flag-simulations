"""Interventions record declared settings; the world measures realized ones from the export."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from redflag_sim.world import World, WorldInvariantError
from redflag_sim.world.export import export
from redflag_sim.world.measure import realized_settings


class Burst:
    name = "burst"

    def __init__(self, plan, outflow=None):
        self.plan = plan  # (day, hh, mm, amount, branch_index)
        self.outflow = outflow

    def propose(self, ctx):
        branches = ctx.world.branches
        out = [
            ctx.post(f"d{i}", ctx.account, "credit", "CASH_DEPOSIT", amount,
                     datetime.fromisoformat(f"2025-03-{day:02d} {hh:02d}:{mm:02d}"), branch_id=branches[b].branch_id)
            for i, (day, hh, mm, amount, b) in enumerate(self.plan)
        ]
        if self.outflow:
            day, hh, amount = self.outflow
            out.append(ctx.post("w", ctx.account, "debit", "WIRE_OUT", amount, datetime.fromisoformat(f"2025-03-{day:02d} {hh:02d}:00")))
        return out


def _world(rule, settings=None) -> World:
    world = World(seed=7)
    c = world.add_customer(occupation="nurse", onboarded="2024-01-01")
    world.open_account(c, opened="2024-01-02", opening_balance=1000)
    world.apply_normal_model(c, start="2025-02-01", end="2025-04-30")
    world.intervene(c, window=("2025-03-10", "2025-03-20"), rule=rule, evidence="rf_x", settings=settings)
    return world


def test_declared_settings_are_exported_to_the_answer_dir(tmp_path: Path) -> None:
    rule = Burst([(10, 9, 0, 9000, 0)])
    paths = export(_world(rule, {"n_deposits": 1, "deposit_amount": 9000}), tmp_path)

    assert json.loads(paths.settings.read_text()) == {"burst": {"deposit_amount": 9000, "n_deposits": 1}}
    observable = "".join(p.read_text() for p in paths.observable_dir.glob("*.csv"))
    assert "n_deposits" not in observable


def test_settings_must_be_json(tmp_path: Path) -> None:
    with pytest.raises(WorldInvariantError, match="JSON"):
        _world(Burst([(10, 9, 0, 9000, 0)]), {"x": object()})


def test_measures(tmp_path: Path) -> None:
    rule = Burst(
        [(10, 17, 0, 9000, 0), (12, 10, 0, 9500, 5), (15, 8, 30, 9200, 8)],
        outflow=(17, 12, 22_000),
    )
    export(_world(rule), tmp_path)

    realized = realized_settings(
        [
            ("n", {"stat": "count", "code": "CASH_DEPOSIT"}),
            ("w", {"stat": "span_days", "code": "CASH_DEPOSIT"}),
            ("amt", {"stat": "amount", "code": "CASH_DEPOSIT"}),
            ("br", {"stat": "distinct_branches", "code": "CASH_DEPOSIT"}),
            ("st", {"stat": "distinct_branch_states", "code": "CASH_DEPOSIT"}),
            ("ch", {"stat": "codes", "direction": "debit"}),
            ("ratio", {"stat": "debit_credit_ratio"}),
            ("delay", {"stat": "outflow_delay_days"}),
            ("none", {"stat": "count", "code": "P2P_IN"}),
        ],
        tmp_path,
    )

    assert realized["n"] == 3
    assert realized["w"] == 6  # Mon 10th .. Sat 15th inclusive
    assert realized["w_hours"] == pytest.approx(5 * 24 - 8.5)
    assert (realized["w_start_time"], realized["w_end_time"]) == ("17:00", "08:30")
    assert realized["amt"] == [9000, 9500]
    assert realized["br"] == 3
    assert realized["st"] == 3  # NY, TX (Houston), CA (Los Angeles)
    assert realized["ch"] == "WIRE_OUT"
    assert realized["ratio"] == pytest.approx(22_000 / 27_700, abs=1e-4)
    assert realized["delay"] == pytest.approx(2 + 3.5 / 24, abs=1e-3)
    assert realized["none"] is None


def test_amount_measure_lists_every_distinct_amount(tmp_path: Path) -> None:
    export(_world(Burst([(10, 9, 0, 9000, 0), (11, 9, 0, 9500, 0), (12, 9, 0, 9000, 0)])), tmp_path)

    realized = realized_settings([("amt", {"stat": "amount", "code": "CASH_DEPOSIT"})], tmp_path)

    assert realized["amt"] == [9000, 9500] and realized["amt_values"] == [9000, 9500]
