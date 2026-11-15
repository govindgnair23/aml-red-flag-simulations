"""Stage B consumes the approval refinements: condition scopes (R62), margins (R63–R64),
amount bands, implied co-occurrences and the playbook guidance for the generator."""

from __future__ import annotations

from dataclasses import replace

import pytest

from redflag_sim.stage_b import accept
from redflag_sim.stage_b.accept import ApprovedDetector, implied
from redflag_sim.stage_b.allocate import strata, usable_range
from redflag_sim.stage_b.episode import (
    amount_band,
    measured,
    slot_mismatches,
)
from redflag_sim.stage_b.feasibility import PositiveProbe, ProbeOutcome, probe_flag
from redflag_sim.stage_b.generator import generator_message

from . import test_accept as ta
from . import test_episode as te
from .conftest import FIXTURES, REPO, make_spec

FUNNEL_POSITIVE = FIXTURES / "funnel_positive.py"


@pytest.fixture(scope="module")
def approved(structuring_card, funnel_card):
    return [ApprovedDetector.from_files(c, REPO / "cards" / c.id / "detector.sql")
            for c in (structuring_card, funnel_card)]


@pytest.fixture
def cards(structuring_card, funnel_card):
    return {"rf_cash_structuring": structuring_card, "rf_funnel_account": funnel_card}


# ------------------------------------------------------------------ scope (finding 1)
def test_stage_b_measures_with_the_condition_scope(funnel_card):
    specs = dict(measured(funnel_card))
    assert specs["outflow_ratio"]["scope"]["codes"] == ["WIRE_OUT", "CASH_WITHDRAWAL", "ATM_WITHDRAWAL", "P2P_OUT"]
    assert specs["n_deposits"] == funnel_card.measure_for(funnel_card.dimension("n_deposits"))


def test_a_tagged_out_of_scope_debit_does_not_move_the_ratio(tmp_path, cards):
    report = te._run(tmp_path, cards, TAGGED_BILL_PAY=True)
    assert report.flag("rf_funnel_account").realized["outflow_ratio"] == pytest.approx(0.9)


def test_an_untagged_scoped_debit_in_the_window_is_a_clean_window_problem(tmp_path, cards):
    report = te._run(tmp_path, cards, EXTRA_ATM=True)
    funnel = report.flag("rf_funnel_account")
    assert funnel.window["outflow_ratio"] > funnel.realized["outflow_ratio"]
    assert any(p.startswith("outflow_ratio:") for p in funnel.clean_mismatches)
    assert not report.ok


def test_the_clean_window_covers_the_customers_other_accounts(tmp_path, cards):
    report = te._run(tmp_path, cards, OTHER_ACCOUNT_CASH=True)
    funnel = report.flag("rf_funnel_account")
    assert funnel.window["n_deposits"] == funnel.realized["n_deposits"] + 1
    assert any("n_deposits" in p for p in funnel.clean_mismatches)


# ----------------------------------------------------------------- margins (finding 2)
def test_inside_a_margin_is_a_problem_and_the_tool_is_not_ok(tmp_path, cards):
    slot = te._slot()
    asked = {**te.FUNNEL, "outflow_ratio": 0.82}
    slot = replace(slot, flags=(slot.flags[0], replace(slot.flags[1], settings=asked)))
    report = te._run(tmp_path, cards, slot=slot, OUTFLOW_SHARE=0.82)
    funnel = report.flag("rf_funnel_account")
    assert funnel.verdict == "either" and not funnel.mismatches
    assert any("roughly" in p and "margin" in p for p in report.problems)
    assert not report.ok and "OK:" not in report.format()


def test_usable_range_drops_the_margin_band(funnel_card, structuring_card):
    lo, hi = usable_range(funnel_card, funnel_card.dimension("outflow_ratio"))
    assert lo > 0.8 + 0.05 + 0.01 - 1e-9 and hi == 1.0
    for layer in strata(funnel_card.dimension("outflow_ratio"), 4, (lo, hi)):
        assert layer[0] >= lo
    # Firm thresholds keep their whole range.
    d = structuring_card.dimension("n_deposits")
    assert usable_range(structuring_card, d) == (float(d.range[0]), float(d.range[1]))


def test_allocated_settings_avoid_the_margin(profiles):
    from redflag_sim.stage_b.allocate import allocate

    allocation = allocate(make_spec(list(profiles), n=12), profiles)
    ratios = [s.flag("rf_funnel_account").settings["outflow_ratio"] for s in allocation.slots
              if "rf_funnel_account" in s.flag_ids]
    assert ratios and all(r > 0.85 for r in ratios)


def test_the_probe_rejects_settings_inside_a_margin(tmp_path, funnel_card):
    probe = PositiveProbe({"rf_funnel_account": funnel_card}, {"rf_funnel_account": FUNNEL_POSITIVE}, tmp_path)
    settings = {"n_deposits": 5, "n_states": 3, "deposit_amount": 3000, "window_days": 10,
                "outflow_channel": "WIRE_OUT", "outflow_ratio": 0.82, "outflow_delay_days": 2}
    outcome = probe("rf_funnel_account", settings)
    assert not outcome.ok
    assert any("margin" in p for p in outcome.problems)


# ------------------------------------------------------------- amount bands (finding 7)
def test_an_amount_setting_allows_a_band(structuring_card):
    assert amount_band(9000) == (8100.0, 9900.0)
    asked = {"deposit_amount": 9000}
    assert slot_mismatches(structuring_card, asked, {"deposit_amount": [8420.17, 9310.5]}) == []
    assert slot_mismatches(structuring_card, asked, {"deposit_amount": 9000}) == []
    assert slot_mismatches(structuring_card, asked, {"deposit_amount": [7000, 9000]})


# ------------------------------------------------------- implied co-occurrence (finding 3)
def test_implied_means_every_cited_row_is_evidence():
    assert implied(["a", "b"], {"a", "b", "c"})
    assert not implied(["a", "x"], {"a", "b"})
    assert not implied([], {"a"})


def _with_other(approved, structuring_card):
    """A third approved card whose detector cites only the structuring deposits."""
    other = replace(structuring_card, id="rf_other_large_cash")
    return [*approved, ApprovedDetector.from_files(other, FIXTURES / "structuring_lenient.sql")]


def test_another_card_firing_only_on_the_evidence_is_masked_without_feedback(tmp_path, approved, structuring_card):
    three = _with_other(approved, structuring_card)
    _, result = ta._check(tmp_path, three, attempt=1)
    assert result.status == "masked", result.record
    assert [m.flag_id for m in result.masked] == ["rf_other_large_cash"]
    assert result.feedback == ()
    assert result.record["implied"] == ["rf_other_large_cash"]


def test_mutation_without_the_implied_rule_asks_the_generator_to_repair(tmp_path, approved, structuring_card,
                                                                         monkeypatch):
    monkeypatch.setattr(accept, "implied", lambda *args, **kwargs: False)
    _, result = ta._check(tmp_path, _with_other(approved, structuring_card), attempt=1)
    assert result.status == "repairable"


def test_the_probe_prefers_settings_that_imply_no_other_flag(profiles):
    spec = make_spec(list(profiles), n=10)
    from redflag_sim.stage_b.allocate import allocate

    slot = next(s for s in allocate(spec, profiles).slots if "rf_funnel_account" in s.flag_ids)
    flag = slot.flag("rf_funnel_account")
    seen = []

    def probe(flag_id, settings):
        seen.append(settings)
        return ProbeOutcome(True, (), ("rf_cash_structuring",) if len(seen) == 1 else ())

    fixed, relaxations = probe_flag(spec, profiles["rf_funnel_account"].card, flag, slot.index, probe)
    assert fixed.settings == seen[1] and relaxations == []

    def always(flag_id, settings):
        return ProbeOutcome(True, (), ("rf_cash_structuring",))

    fixed, relaxations = probe_flag(spec, profiles["rf_funnel_account"].card, flag, slot.index, always)
    assert fixed.settings == flag.settings
    assert [r.kind for r in relaxations] == ["implied_co_occurrence"]


def test_positive_probe_reports_detectors_that_fire_on_the_evidence(tmp_path, funnel_card, structuring_card):
    probe = PositiveProbe(
        {"rf_funnel_account": funnel_card}, {"rf_funnel_account": FUNNEL_POSITIVE}, tmp_path,
        detectors={"rf_other_large_cash": FIXTURES / "structuring_lenient.sql",
                   "rf_funnel_account": REPO / "cards" / "rf_funnel_account" / "detector.sql"},
    )
    small = {"n_deposits": 5, "n_states": 3, "deposit_amount": 3000, "window_days": 10,
             "outflow_channel": "WIRE_OUT", "outflow_ratio": 0.9, "outflow_delay_days": 2}
    outcome = probe("rf_funnel_account", small)
    assert outcome.ok, outcome.problems
    assert outcome.implies == ()  # $3,000 deposits don't look like large cash
    big = probe("rf_funnel_account", {**small, "deposit_amount": 9000})
    assert big.ok, big.problems
    assert big.implies == ("rf_other_large_cash",)


# --------------------------------------------------------------- playbooks (finding 4)
def test_the_generator_gets_generator_fragments_only(structuring_card):
    tagged = replace(structuring_card, tags=("1A",))
    message = generator_message(ta._slot(), {"rf_cash_structuring": tagged})
    fragments = REPO / "src" / "redflag_sim" / "playbooks" / "1A"
    assert (fragments / "generator.md").read_text().strip().splitlines()[0] in message
    for other in ("card_author.md", "example_author.md", "detector_author.md"):
        assert (fragments / other).read_text().strip().splitlines()[0] not in message
    untagged = generator_message(ta._slot(), {"rf_cash_structuring": structuring_card})
    assert "Amount-based red flags" not in untagged
