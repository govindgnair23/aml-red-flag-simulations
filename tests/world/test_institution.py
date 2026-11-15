from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from redflag_sim.world.codes import CODES
from redflag_sim.world.institution import (
    ALWAYS_OFFERED,
    CUSTOMER_TYPES,
    INSTITUTION_ERROR_PREFIX,
    PLAIN_NAMES,
    Limit,
    Profile,
    ProfileError,
    daily_problems,
    load_profile,
    posting_problem,
    prompt_text,
    save_profile,
)


def _with(**changes) -> Profile:
    data = Profile.default().to_dict()
    data.update(changes)
    return Profile.from_dict(data)


def test_defaults_match_the_spec():
    p = Profile.default()
    assert p.offered == frozenset(CODES)
    assert p.limit("ATM_WITHDRAWAL", "individual") == Limit(daily=Decimal(1000))
    assert p.limit("ATM_WITHDRAWAL", "business") == Limit(daily=Decimal(1000))
    assert p.limit("CARD_PURCHASE", "individual").daily == Decimal(5000)
    assert p.limit("CARD_PURCHASE", "business").daily == Decimal(10000)
    assert p.limit("P2P_OUT", "individual").daily == Decimal(2500)
    assert p.limit("P2P_OUT", "business").daily == Decimal(10000)
    assert p.limit("WIRE_OUT", "business") == Limit()
    assert p.limit("CASH_WITHDRAWAL", "individual") == Limit()  # teller cash is never capped
    assert (p.teller_days, p.teller_open, p.teller_close) == (frozenset(range(6)), 8, 18)
    assert CUSTOMER_TYPES == ("individual", "business")


def test_round_trip_and_hash_ignore_version(tmp_path):
    p = Profile.default()
    path = tmp_path / "institution.yaml"
    save_profile(p, path)
    assert load_profile(path) == p

    bumped = Profile.from_dict({**p.to_dict(), "version": 7})
    assert bumped.version == 7
    assert bumped.sha256() == p.sha256()

    data = p.to_dict()
    data["limits"]["P2P_OUT"]["individual"]["daily"] = 3000
    assert Profile.from_dict(data).sha256() != p.sha256()


def test_limits_on_a_switched_off_type_are_ignored():
    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c != "ATM_WITHDRAWAL"]
    p = Profile.from_dict(data)
    assert "ATM_WITHDRAWAL" not in p.to_dict()["limits"]
    assert p.limit("ATM_WITHDRAWAL", "individual") == Limit()


@pytest.mark.parametrize("bad, field", [
    ({"offered": ["NOT_A_CODE"]}, "NOT_A_CODE"),
    ({"limits": {"ATM_WITHDRAWAL": {"trust": {"daily": 5}}}}, "trust"),
    ({"limits": {"ATM_WITHDRAWAL": {"individual": {"daily": -1}}}}, "daily"),
    ({"limits": {"ATM_WITHDRAWAL": {"individual": {"weekly": 5}}}}, "weekly"),
    ({"limits": {"NOT_A_CODE": {"individual": {"daily": 5}}}}, "NOT_A_CODE"),
    ({"teller_hours": {"days": ["Mon"], "open": 18, "close": 8}}, "teller"),
    ({"teller_hours": {"days": ["Funday"], "open": 8, "close": 18}}, "Funday"),
    ({"version": "two"}, "version"),
])
def test_bad_profiles_raise_profile_error_naming_the_field(bad, field):
    data = Profile.default().to_dict()
    data.update(bad)
    with pytest.raises(ProfileError, match=field):
        Profile.from_dict(data)


def test_always_offered_types_cannot_be_switched_off():
    assert {"PAYROLL", "BILL_PAY", "CARD_PURCHASE", "ACH_CREDIT", "ACH_DEBIT"} == set(ALWAYS_OFFERED)
    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c != "PAYROLL"]
    with pytest.raises(ProfileError, match="PAYROLL"):
        Profile.from_dict(data)


def test_internal_transfers_are_on_or_off_together():
    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c != "INTERNAL_TRANSFER_IN"]
    with pytest.raises(ProfileError, match="INTERNAL_TRANSFER"):
        Profile.from_dict(data)


def test_not_a_mapping_raises_profile_error(tmp_path):
    path = tmp_path / "institution.yaml"
    path.write_text("- just\n- a list\n")
    with pytest.raises(ProfileError):
        load_profile(path)
    path.write_text("offered: [unclosed\n")
    with pytest.raises(ProfileError):
        load_profile(path)


def test_posting_problem_cases():
    p = Profile.default()
    monday_noon = datetime.fromisoformat("2025-01-13T12:00")
    assert posting_problem(p, "CASH_DEPOSIT", Decimal(100), monday_noon, "individual", branch_channel=True) is None

    no_wire = _with(offered=[c for c in CODES if c != "WIRE_OUT"])
    msg = posting_problem(no_wire, "WIRE_OUT", Decimal(10), monday_noon, "individual", branch_channel=False)
    assert msg.startswith(INSTITUTION_ERROR_PREFIX) and "not offered" in msg

    data = p.to_dict()
    data["limits"]["WIRE_OUT"] = {"individual": {"per_transaction": 1000}}
    capped = Profile.from_dict(data)
    assert posting_problem(capped, "WIRE_OUT", Decimal("1000.00"), monday_noon, "individual",
                           branch_channel=False) is None
    msg = posting_problem(capped, "WIRE_OUT", Decimal("1000.01"), monday_noon, "individual", branch_channel=False)
    assert msg.startswith(INSTITUTION_ERROR_PREFIX) and "per transaction" in msg
    assert posting_problem(capped, "WIRE_OUT", Decimal(5000), monday_noon, "business", branch_channel=False) is None

    sunday = datetime.fromisoformat("2025-01-12T12:00")
    msg = posting_problem(p, "CASH_DEPOSIT", Decimal(1), sunday, "individual", branch_channel=True)
    assert msg.startswith(INSTITUTION_ERROR_PREFIX) and "teller hours" in msg
    closing = datetime.fromisoformat("2025-01-13T18:00")
    assert "teller hours" in posting_problem(p, "CASH_DEPOSIT", Decimal(1), closing, "individual",
                                             branch_channel=True)
    opening = datetime.fromisoformat("2025-01-13T08:00")
    assert posting_problem(p, "CASH_DEPOSIT", Decimal(1), opening, "individual", branch_channel=True) is None
    # Non-branch channels ignore teller hours.
    assert posting_problem(p, "ATM_WITHDRAWAL", Decimal(1), sunday, "individual", branch_channel=False) is None


def test_daily_problems_sum_per_account_day_and_code():
    p = Profile.default()
    d1, d2 = date(2025, 1, 13), date(2025, 1, 14)
    ok = [("a", "individual", "ATM_WITHDRAWAL", Decimal(600), d1),
          ("a", "individual", "ATM_WITHDRAWAL", Decimal(400), d1),
          ("b", "individual", "ATM_WITHDRAWAL", Decimal(1000), d1),
          ("a", "individual", "ATM_WITHDRAWAL", Decimal(1000), d2),
          ("a", "individual", "CARD_PURCHASE", Decimal(4000), d1)]
    assert daily_problems(p, ok) == []

    over = [*ok, ("a", "individual", "ATM_WITHDRAWAL", Decimal("0.01"), d1),
            ("a", "individual", "ATM_WITHDRAWAL", Decimal(5), d1)]
    problems = daily_problems(p, over)
    assert len(problems) == 1  # one message per account/day/code
    assert problems[0].startswith(INSTITUTION_ERROR_PREFIX)
    assert "spread them over more days or use another channel" in problems[0]

    card = [("c", "business", "CARD_PURCHASE", Decimal(9000), d1)]
    assert daily_problems(p, card) == []
    assert len(daily_problems(p, [("c", "individual", "CARD_PURCHASE", Decimal(9000), d1)])) == 1


def test_plain_names_and_prompt_text():
    assert set(PLAIN_NAMES) == set(CODES)
    assert PLAIN_NAMES["ATM_WITHDRAWAL"] == "ATM withdrawal"
    assert PLAIN_NAMES["P2P_OUT"] == "Person-to-person transfer out"
    no_wire = _with(offered=[c for c in CODES if c != "WIRE_OUT"])
    text = prompt_text(no_wire)
    assert "WIRE_OUT" in text and "not offered" in text.lower()
    assert "$1,000 a day per account" in text
    assert "Monday" in text and "08:00" in text and "18:00" in text
