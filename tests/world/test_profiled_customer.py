"""The one trusted generation path: ``World.add_profiled_customer`` and its export."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from redflag_sim.cards import load_card
from redflag_sim.segments import activity
from redflag_sim.segments.template import Range, SegmentTemplate, validate_template
from redflag_sim.segments.truth import draw_true_profile
from redflag_sim.stage_a.examples import run_example
from redflag_sim.stage_a.tools import background_world, background_worlds
from redflag_sim.world import Fixed, Uniform, World, WorldInvariantError
from redflag_sim.world.export import export
from redflag_sim.world.institution import Profile
from redflag_sim.world.rules import CashDeposits, Payments

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "fixtures" / "segments"
START, END = date(2025, 1, 1), date(2025, 6, 30)


def template(name: str) -> SegmentTemplate:
    return SegmentTemplate.from_dict(json.loads((FIXTURES / f"{name}.json").read_text()))


RESTAURANT, SALARIED = template("restaurant"), template("salaried")


def _world(seed: int) -> World:
    world = World(seed=seed)
    for i, t in enumerate((RESTAURANT, SALARIED)):
        world.add_profiled_customer(draw_true_profile(world, t, f"population/{i}"), history_start=START, end=END)
    return world


def test_same_seed_same_profile_and_rows(tmp_path: Path) -> None:
    for name in ("a", "b"):
        export(_world(7), tmp_path / name)
    for rel in ("answer/true_profiles.json", "observable/transactions.csv", "observable/customers.csv"):
        assert (tmp_path / "a" / rel).read_bytes() == (tmp_path / "b" / rel).read_bytes(), rel
    export(_world(8), tmp_path / "c")
    assert (tmp_path / "a/observable/transactions.csv").read_bytes() != \
        (tmp_path / "c/observable/transactions.csv").read_bytes()


def test_profiled_customer_is_declared_and_recorded(tmp_path: Path) -> None:
    world = World(seed=2)
    profile = draw_true_profile(world, RESTAURANT, "slot/0")
    customer = world.add_profiled_customer(profile.to_dict(), history_start=START, end=END)

    assert world.true_profiles == {customer.customer_id: profile}
    declared = activity.declared_fields(profile)
    assert customer.type == "business" and customer.occupation_or_industry == profile.industry
    assert customer.expected_monthly_volume == declared["expected_monthly_volume"]
    assert customer.onboarded_date <= START
    (account,) = world.accounts_of(customer)
    assert account.opened_date <= START and float(account.opening_balance) == profile.facts["opening_balance"]
    assert min(t.ts.date() for t in world.ledger) >= START

    export(world, tmp_path)
    saved = json.loads((tmp_path / "answer" / "true_profiles.json").read_text())
    assert saved == {customer.customer_id: profile.to_dict()}
    observable = "".join(p.read_text() for p in (tmp_path / "observable").glob("*.csv"))
    assert profile.profile_id not in observable and profile.segment_id not in observable


def test_a_profile_is_used_once_and_malformed_ones_are_refused() -> None:
    world = World(seed=2)
    profile = draw_true_profile(world, RESTAURANT, "slot/0")
    world.add_profiled_customer(profile, history_start=START, end=END)
    with pytest.raises(WorldInvariantError, match="already"):
        world.add_profiled_customer(profile, history_start=START, end=END)
    with pytest.raises(WorldInvariantError, match="profile"):
        world.add_profiled_customer({"industry": "restaurant"}, history_start=START, end=END)


def test_worlds_without_profiles_write_no_profile_file(tmp_path: Path) -> None:
    world = World(seed=1)
    customer = world.add_customer(occupation="nurse", onboarded="2025-01-01")
    world.open_account(customer, opened="2025-01-01", opening_balance=3_000)
    world.apply_normal_model(customer, start="2025-02-01", end="2025-03-31")
    export(world, tmp_path)
    assert sorted(p.name for p in (tmp_path / "answer").iterdir()) == [
        "evidence.csv", "institution.json", "settings.json"]


@pytest.mark.parametrize("t", [RESTAURANT, SALARIED], ids=lambda t: t.segment_id)
def test_profile_rules_keep_replaceable_names(t: SegmentTemplate) -> None:
    world = World(seed=4)
    profile = draw_true_profile(world, t, "slot/0")
    names = {r.name for r in activity.rules_for(profile)}
    expected = ({"card_settlements", "supplier_payments", "staff_payroll", "rent", "cash_deposits"}
                if t.customer_type == "business" else
                {"salary", "rent", "card_spend", "cash_deposits", "atm_withdrawals"})
    assert expected <= names
    customer = world.add_profiled_customer(profile, history_start=START, end=END)
    world.intervene(customer, window=(date(2025, 3, 10), date(2025, 3, 14)),
                    rule=CashDeposits(count=3, amount=Uniform(900, 1_500)), replace="cash_deposits",
                    evidence="planted", name="planted_cash")
    ledger = world.build()
    window = [x for x in ledger if x.code == "CASH_DEPOSIT" and date(2025, 3, 10) <= x.ts.date() <= date(2025, 3, 14)]
    assert len(window) == 3 and all(x.evidence == "planted" for x in window)


#: The replaceable names the brief lists, per customer type: present whatever the facts are.
BRIEF_NAMES = {
    "business": ("card_settlements", "supplier_payments", "staff_payroll", "rent", "cash_deposits"),
    "individual": ("salary", "rent", "card_spend", "cash_deposits", "atm_withdrawals"),
}
ZEROED = {
    "business": {"rent": Range(0, 0), "employees": Range(0, 0), "regular_suppliers": Range(0, 0),
                 "foreign_supplier_share": Range(0, 0), "cash_share_of_receipts": Range(0, 0),
                 "check_share_of_receipts": Range(0, 0), "card_share_of_receipts": Range(1, 1)},
    "individual": {"housing_payment": Range(0, 0), "cash_income_share": Range(1, 1),
                   "card_purchases_per_month": Range(0, 0), "atm_withdrawals_per_month": Range(0, 0),
                   "check_deposits_per_month": Range(0, 0), "foreign_wires_per_year": Range(0, 0)},
}


@pytest.mark.parametrize("t", [RESTAURANT, SALARIED], ids=lambda t: t.segment_id)
def test_every_replaceable_name_survives_zero_valued_facts(t: SegmentTemplate) -> None:
    zeroed = replace(t, settings={**t.settings, **ZEROED[t.customer_type]})
    assert validate_template(zeroed, Profile.default()) == []
    world = World(seed=12)
    profile = draw_true_profile(world, zeroed, "slot/0")
    names = [r.name for r in activity.rules_for(profile)]
    assert set(BRIEF_NAMES[t.customer_type]) <= set(names) and len(names) == len(set(names))
    customer = world.add_profiled_customer(profile, history_start=START, end=END)
    for i, name in enumerate(BRIEF_NAMES[t.customer_type]):
        day = date(2025, 2 + i, 10)
        world.intervene(customer, window=(day, day), replace=name, name=f"planted_{i}", evidence="planted",
                        rule=Payments(name=f"planted_{i}", code="ACH_CREDIT", count=1, amount=Fixed(500)))
    ledger = world.build()
    assert sum(1 for x in ledger if x.evidence == "planted") == len(BRIEF_NAMES[t.customer_type])
    zero_codes = {"business": {"BILL_PAY", "ACH_DEBIT", "CASH_DEPOSIT"},
                  "individual": {"PAYROLL", "BILL_PAY", "CARD_PURCHASE", "ATM_WITHDRAWAL"}}[t.customer_type]
    assert not {x.code for x in ledger if x.evidence is None} & zero_codes


# ------------------------------------------------------------------ nothing else moves
#: SHA-256 of customers, accounts, transactions and branches CSVs for every committed example (positive and
#: near misses) and every fixed background world, as the code before this branch (ffb5869) builds them.
GOLDEN = {
    "rf_cash_structuring/near_miss_c1": (
        "5f1ee0288ea0ec4e9d8b75303b472641a9c7631b4b0574a32aa20931fbad86ae",
        "864b0897c882abb70e39133c9bacca183aa6d5db8221030271599b8ffc78089a",
        "f10f3475969e14533cffdb887b90a1fe768329974ffcfb2ad91ac2de44fce791",
        "28dbcd80b960d6fe9384d70d6eb710ebc3525e929a1806f07e88283e181872db",
    ),
    "rf_cash_structuring/near_miss_c2": (
        "5f1ee0288ea0ec4e9d8b75303b472641a9c7631b4b0574a32aa20931fbad86ae",
        "864b0897c882abb70e39133c9bacca183aa6d5db8221030271599b8ffc78089a",
        "9c94bfca93184b43497937bc7e9114b33a33ed8cf5f66cf5dbb1218c3da8fb00",
        "28dbcd80b960d6fe9384d70d6eb710ebc3525e929a1806f07e88283e181872db",
    ),
    "rf_cash_structuring/near_miss_c3": (
        "5f1ee0288ea0ec4e9d8b75303b472641a9c7631b4b0574a32aa20931fbad86ae",
        "864b0897c882abb70e39133c9bacca183aa6d5db8221030271599b8ffc78089a",
        "b1c6d264bbb02dd98ca54ee848ffbd085bfcb9eab48902a6de469dff18163f37",
        "28dbcd80b960d6fe9384d70d6eb710ebc3525e929a1806f07e88283e181872db",
    ),
    "rf_cash_structuring/near_miss_c4": (
        "5f1ee0288ea0ec4e9d8b75303b472641a9c7631b4b0574a32aa20931fbad86ae",
        "864b0897c882abb70e39133c9bacca183aa6d5db8221030271599b8ffc78089a",
        "8473eb9fe66ddcae9871bce99f9adafce7b9f14c9f912c40d4bb4a7158b9311d",
        "28dbcd80b960d6fe9384d70d6eb710ebc3525e929a1806f07e88283e181872db",
    ),
    "rf_cash_structuring/positive": (
        "5f1ee0288ea0ec4e9d8b75303b472641a9c7631b4b0574a32aa20931fbad86ae",
        "864b0897c882abb70e39133c9bacca183aa6d5db8221030271599b8ffc78089a",
        "ee99c0cc5ad5591a04d79f8a4d67fbc41bab3d2625e10d9bd85bde41c8d38dc0",
        "28dbcd80b960d6fe9384d70d6eb710ebc3525e929a1806f07e88283e181872db",
    ),
    "rf_funnel_account/near_miss_c1": (
        "82350e8b813fd977ae806790b68fc0a4fa9f6e730ef05cbb3253184f9f9036d4",
        "5811af43108db070ba11ac687cfb34eb8fea5634eeb4aac6313fc1cdd1dfb7a4",
        "dc2b773b5423152924331c37e0867a2350d45b54d10a7a3b5277e2e59dde39a9",
        "402b9ccc36f3a23bbd0b786b463585e5cf5bf0e8d5e63f7b480ca8183c50c726",
    ),
    "rf_funnel_account/near_miss_c2": (
        "82350e8b813fd977ae806790b68fc0a4fa9f6e730ef05cbb3253184f9f9036d4",
        "5811af43108db070ba11ac687cfb34eb8fea5634eeb4aac6313fc1cdd1dfb7a4",
        "ded8acc0b84ba60575025168c80d99142640554e05abb934da3743474a4403fc",
        "402b9ccc36f3a23bbd0b786b463585e5cf5bf0e8d5e63f7b480ca8183c50c726",
    ),
    "rf_funnel_account/near_miss_c3": (
        "82350e8b813fd977ae806790b68fc0a4fa9f6e730ef05cbb3253184f9f9036d4",
        "5811af43108db070ba11ac687cfb34eb8fea5634eeb4aac6313fc1cdd1dfb7a4",
        "0fefb1d4cd11358eb225fa34cfd47cc1f0454126180618d2e1d045ea3c4eb09f",
        "402b9ccc36f3a23bbd0b786b463585e5cf5bf0e8d5e63f7b480ca8183c50c726",
    ),
    "rf_funnel_account/near_miss_c4": (
        "82350e8b813fd977ae806790b68fc0a4fa9f6e730ef05cbb3253184f9f9036d4",
        "5811af43108db070ba11ac687cfb34eb8fea5634eeb4aac6313fc1cdd1dfb7a4",
        "b23bb1af8e185f68f926bd95fbef0ad68419fa771f508135e0d4517415b2167b",
        "402b9ccc36f3a23bbd0b786b463585e5cf5bf0e8d5e63f7b480ca8183c50c726",
    ),
    "rf_funnel_account/positive": (
        "82350e8b813fd977ae806790b68fc0a4fa9f6e730ef05cbb3253184f9f9036d4",
        "5811af43108db070ba11ac687cfb34eb8fea5634eeb4aac6313fc1cdd1dfb7a4",
        "5ffe1d173ad620c04e207fb6d3a2de57017f23a53ac6fe7c589438c0c872d39d",
        "402b9ccc36f3a23bbd0b786b463585e5cf5bf0e8d5e63f7b480ca8183c50c726",
    ),
    "seed_20260930": (
        "a748c21be47fea9d6ee78689d2af7503a888d713a1b4058775d50bc0ca68d609",
        "4a6f28304c9943bf8f30879c4a5aa05cae21dda4d1384838e7caa889c796e06a",
        "f198fcc61e1063b927a01170f6b2dcdbd4068195e4441432a0421ac8ba1717d8",
        "f79cad00a8e49e0ed1ace161795ebc3cec1162a5d2963c5826fb4ac789ca199d",
    ),
    "seed_20261001": (
        "f79a5b8e4a8f09ec19b7008a0fc277bbaa6b002b359c1387f166480d15cd6b33",
        "d321cdfdf8eb1e8c4f798888d4ec1912a4cbb2ed1388a757d689a04dbf406b67",
        "584909cc63474fb25d94e3c643e5a9c5e4841eddd784bd52114f2eb2ede17013",
        "2ad15e8c2c822f3515ca7a5383ad69283dbe28dcee2841f06dfcda2e642c737a",
    ),
    "seed_20261002": (
        "83dae8f563b6644f2a8fa5d63f0132fa0fa275a42c6f4fb3b4b3f9f724d9990f",
        "351b23925d49b6b105471404a6efa3b8a7c8806d827b986e6945e0b333b20a98",
        "bc44341e78b7285408d5d9aa5340118b2fb0d7c05f72c564aab387c678fe1f67",
        "f9b3d59a3e9c3dda8f34a51e79b6f99b4a957da310be050d9981b45e206854c4",
    ),
    "seed_20261003": (
        "8525a956c631ca86fd7a6b843df1b554b159669e1624c7430f14b8a134dbf467",
        "dad4848fe09f9b78a0dd5fddc07fcfc5e707f4b17508557413af3374a3eb8589",
        "b0b34c51b90efc6f798cbbfde0a658dedb26e00a88cdfbed1a1b1dd7f2b4e0d6",
        "fa40fe58542a789daf07757709af8a2190551d5557f5461a66a87cdb8955b138",
    ),
    "seed_20261004": (
        "3401fb36cff4ad478ac5d449758a41ab228b369c50d242c973f74970d8589ba5",
        "b16e3c27f4b898963b661277135b30c262ce1b33197375bf75649ded5d56aa9d",
        "5169e97fffcd05cf347e2e00cc6bf919a3d945ff71c5c1deaf1bfbc566316316",
        "a4a90171167a2b189d3ad256ae617c52ca82408e0b418a2d944b3bf8fe0b6aa4",
    ),
    "smoke": (
        "32f401d686ac74b1a54749c8fa5d5be60b0a7314a03af6836dfc284055550a34",
        "f26513dfae5431d47d830d087faac46b695c76953192fa15189b031bc6d38975",
        "75ef01098783c7c8adffe55dc3d196c8f99d09231ba4f85e7968f021326e8acd",
        "f79cad00a8e49e0ed1ace161795ebc3cec1162a5d2963c5826fb4ac789ca199d",
    ),
}


def _hashes(observable: Path) -> tuple[str, ...]:
    return tuple(hashlib.sha256((observable / f"{t}.csv").read_bytes()).hexdigest()
                 for t in ("customers", "accounts", "transactions", "branches"))


def test_existing_defaults_are_untouched(tmp_path: Path) -> None:
    """Committed examples run only in the sandbox (run_example); background worlds in-process."""
    built = {}
    for card_dir in sorted(p for p in (REPO / "cards").iterdir() if (p / "examples").is_dir()):
        for script in sorted((card_dir / "examples").glob("*.py")):
            run = run_example(script, tmp_path / card_dir.name / script.stem)
            assert run.ok, (script.name, run.error)
            built[f"{card_dir.name}/{script.stem}"] = _hashes(run.observable_dir)
            assert not (run.world_dir / "answer" / "true_profiles.json").exists()
    for observable in background_worlds(tmp_path / "background"):
        built[observable.parent.name] = _hashes(observable)
    built["smoke"] = _hashes(background_world(tmp_path / "smoke"))
    assert built == GOLDEN


def test_true_profiles_hold_no_flag_words(tmp_path: Path) -> None:
    export(_world(7), tmp_path)
    text = (tmp_path / "answer" / "true_profiles.json").read_text().lower()
    cards = [load_card(p.parent) for p in sorted((REPO / "cards").glob("*/card.yaml"))]
    assert cards
    strings: set[str] = set()

    def walk(value) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                strings.add(k.lower())
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str):
            strings.add(value.lower())

    walk(json.loads(text))
    for card in cards:
        assert card.id.lower() not in text
        assert not {t.lower() for t in card.tags} & strings
    assert "evidence" not in text
