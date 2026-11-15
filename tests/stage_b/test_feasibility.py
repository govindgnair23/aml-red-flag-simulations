"""The feasibility probe: settings vectors checked on the card's positive example, no model calls."""

from __future__ import annotations

from dataclasses import replace

import pytest

from redflag_sim.stage_b.allocate import allocate
from redflag_sim.stage_b.feasibility import (
    FeasibilityError,
    PositiveProbe,
    ProbeOutcome,
    flag_profile,
    probe_allocation,
)

from .conftest import FIXTURES, REPO, make_spec

STRUCTURING_POSITIVE = REPO / "tests" / "stage_a" / "fixtures" / "structuring_positive.py"
FUNNEL_POSITIVE = FIXTURES / "funnel_positive.py"


class FakeProbe:
    """Infeasible when ``infeasible(flag_id, settings)`` says so; records every call."""

    def __init__(self, infeasible):
        self.infeasible = infeasible
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, flag_id, settings):
        self.calls.append((flag_id, dict(settings)))
        if self.infeasible(flag_id, settings):
            return ProbeOutcome(False, ("n_states: asked for 5, built 4",))
        return ProbeOutcome(True)


def _too_many_states(flag_id, settings):
    return flag_id == "rf_funnel_account" and settings.get("n_states", 0) > settings.get("n_deposits", 99)


def _planted(spec, profiles):
    """An allocation with the infeasible funnel vector planted in its first funnel slot."""
    allocation = allocate(spec, profiles)
    i, slot = next((i, s) for i, s in enumerate(allocation.slots) if "rf_funnel_account" in s.flag_ids)
    flag = slot.flag("rf_funnel_account")
    planted = replace(flag, settings={**flag.settings, "n_states": 5, "n_deposits": 4},
                      strata={**flag.strata, "n_states": [5, 5], "n_deposits": [4, 9]})
    slots = list(allocation.slots)
    slots[i] = replace(slot, flags=tuple(planted if f.flag_id == "rf_funnel_account" else f for f in slot.flags))
    return replace(allocation, slots=tuple(slots)), i


def test_an_infeasible_vector_is_resampled(profiles):
    spec = make_spec(list(profiles), n=10)
    allocation, i = _planted(spec, profiles)
    probe = FakeProbe(_too_many_states)
    probed = probe_allocation(spec, profiles, allocation, probe)
    fixed = probed.slots[i].flag("rf_funnel_account").settings
    assert fixed["n_states"] <= fixed["n_deposits"]
    assert fixed["n_states"] == 5  # resampled inside the planted stratum
    assert ("rf_funnel_account", {**fixed}) in probe.calls
    assert not [r for r in probed.relaxations if r.slot_index == i]


def test_after_the_bound_the_stratum_is_relaxed_and_reported(profiles):
    spec = make_spec(["rf_funnel_account"], n=1, k=1, min_multi=0)
    allocation, i = _planted(spec, profiles)

    def stratum_infeasible(flag_id, settings):  # any n_states of 5 fails
        return flag_id == "rf_funnel_account" and settings.get("n_states") == 5

    probe = FakeProbe(stratum_infeasible)
    probed = probe_allocation(spec, profiles, allocation, probe, bound=5)
    # The planted vector plus 5 resamples inside its stratum, then the full range.
    assert all(c[1]["n_states"] == 5 for c in probe.calls[:6])
    assert len(probe.calls) >= 7
    relaxed = [r for r in probed.relaxations if r.slot_index == i]
    assert [r.kind for r in relaxed] == ["infeasible_stratum"]
    assert "rf_funnel_account" in relaxed[0].detail
    fixed = probed.slots[i].flag("rf_funnel_account")
    assert fixed.settings["n_states"] != 5
    assert fixed.strata["n_states"] == [2, 5]  # the full range


def test_nothing_feasible_falls_back_to_the_example_defaults(profiles):
    spec = make_spec(["rf_funnel_account"], n=1, k=1, min_multi=0)
    allocation = allocate(spec, profiles)
    probe = FakeProbe(lambda flag_id, settings: bool(settings))
    probed = probe_allocation(spec, profiles, allocation, probe, bound=2)
    assert [r.kind for r in probed.relaxations] == ["infeasible_stratum", "infeasible_settings"]
    assert probed.slots[0].flags[0].settings == {}


def test_a_broken_positive_is_an_error(profiles):
    spec = make_spec(["rf_funnel_account"], n=1, k=1, min_multi=0)
    allocation = allocate(spec, profiles)
    with pytest.raises(FeasibilityError, match="rf_funnel_account"):
        probe_allocation(spec, profiles, allocation, FakeProbe(lambda *_: True), bound=1)


def test_feasible_vectors_are_probed_once_each(profiles):
    spec = make_spec(list(profiles), n=10)
    allocation = allocate(spec, profiles)
    probe = FakeProbe(lambda *_: False)
    assert probe_allocation(spec, profiles, allocation, probe) == allocation
    assert len(probe.calls) == sum(len(s.flags) for s in allocation.slots)


# ------------------------------------------------------------------ real sandbox runs
def test_positive_probe_rejects_a_planted_infeasible_vector(tmp_path, funnel_card):
    probe = PositiveProbe({"rf_funnel_account": funnel_card}, {"rf_funnel_account": FUNNEL_POSITIVE}, tmp_path)
    settings = {"n_deposits": 4, "n_states": 5, "deposit_amount": 5000, "window_days": 10,
                "outflow_channel": "WIRE_OUT", "outflow_ratio": 0.9, "outflow_delay_days": 2}
    bad = probe("rf_funnel_account", settings)
    assert not bad.ok
    assert any("n_states" in p for p in bad.problems)
    good = probe("rf_funnel_account", {**settings, "n_states": 3})
    assert good.ok, good.problems
    assert probe("rf_funnel_account", {**settings, "n_states": 3}) is good  # cached


def test_positive_probe_reports_an_oracle_failure(tmp_path, structuring_card):
    probe = PositiveProbe({"rf_cash_structuring": structuring_card},
                          {"rf_cash_structuring": STRUCTURING_POSITIVE}, tmp_path)
    outcome = probe("rf_cash_structuring", {"n_deposits": 4, "window_days": 4, "deposit_amount": 10000,
                                            "n_accounts": 2, "n_branches": 2})
    assert not outcome.ok
    assert any("c2" in p for p in outcome.problems)


def test_flag_profile_reads_the_positive_interventions(tmp_path, structuring_card):
    profile = flag_profile(structuring_card, STRUCTURING_POSITIVE, tmp_path)
    assert profile.interventions == (("deposit_burst", "cash_deposits"),)


# ------------------------------------------------------------------ institution profile
def _without(*codes):
    from redflag_sim.world.institution import Profile

    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c not in codes]
    return Profile.from_dict(data)


def test_positive_probe_reports_an_institution_breach(tmp_path, funnel_card):
    from redflag_sim.world.institution import INSTITUTION_ERROR_PREFIX

    probe = PositiveProbe({"rf_funnel_account": funnel_card}, {"rf_funnel_account": FUNNEL_POSITIVE}, tmp_path)
    outcome = probe("rf_funnel_account", {"n_deposits": 6, "n_states": 2, "deposit_amount": 5000, "window_days": 10,
                                          "outflow_channel": "ATM_WITHDRAWAL", "outflow_ratio": 0.9,
                                          "outflow_delay_days": 2})
    assert not outcome.ok
    assert any(INSTITUTION_ERROR_PREFIX in p for p in outcome.problems)


def test_flag_profile_survives_a_default_the_institution_forbids(tmp_path, funnel_card):
    # The funnel positive's default outflow channel is WIRE_OUT.
    profile = flag_profile(funnel_card, FUNNEL_POSITIVE, tmp_path, institution=_without("WIRE_OUT"))
    assert profile.interventions == (("regional_cash_and_outflows", "cash_deposits"),)


def test_probe_fallback_uses_an_offered_channel_when_the_defaults_breach(tmp_path, funnel_card, profiles):
    from redflag_sim.stage_b.feasibility import probe_flag

    institution = _without("WIRE_OUT")
    spec = make_spec(["rf_funnel_account"], n=2)
    allocation = allocate(spec, {"rf_funnel_account": profiles["rf_funnel_account"]})
    flag = allocation.slots[0].flag("rf_funnel_account")
    probe = PositiveProbe({"rf_funnel_account": funnel_card}, {"rf_funnel_account": FUNNEL_POSITIVE}, tmp_path,
                          institution=institution)
    every_vector_fails = replace(flag, settings={**flag.settings, "n_states": 9, "n_deposits": 4})

    def only_defaults(flag_id, settings):  # sampled vectors fail; the fallbacks really run
        if settings and "n_deposits" in settings:
            return ProbeOutcome(False, ("planted",))
        return probe(flag_id, settings)

    fixed, relaxations = probe_flag(spec, funnel_card, every_vector_fails, 0, only_defaults, bound=1,
                                    institution=institution)
    assert fixed.settings and fixed.settings.get("outflow_channel") != "WIRE_OUT"
    assert relaxations[-1].kind == "infeasible_settings"
