"""App fixes from the merged-branch review: the example snapshot and the user's evidence pack."""

from __future__ import annotations

import io
import shutil
import zipfile
from dataclasses import replace
from pathlib import Path

import yaml

from redflag_sim.app.evidence_pack import build_pack, user_card_text
from redflag_sim.app.service import _params_snapshot
from redflag_sim.cards import dump_card_text, load_card

REPO = Path(__file__).resolve().parents[2]


def test_a_firm_to_approximate_change_changes_the_example_snapshot():
    card = load_card(REPO / "cards" / "rf_funnel_account")
    ref = "c3.min_deposits"
    before = _params_snapshot(card)
    p = card.param(ref)
    conditions = tuple(
        replace(c, params={**c.params, "min_deposits": replace(p, precision="approximate", margin=1)})
        if c.id == "c3" else c for c in card.conditions)
    changed = replace(card, conditions=conditions)
    assert changed.param(ref).value == p.value
    assert _params_snapshot(changed) != before


def test_the_evidence_pack_card_has_no_internal_tags(tmp_path):
    card_dir = tmp_path / "rf_funnel_account"
    shutil.copytree(REPO / "cards" / "rf_funnel_account", card_dir)
    card = load_card(card_dir)
    tagged = replace(card, tags=("1A",), playbooks={"1A": "abcdef0123456789"})
    (card_dir / "card.yaml").write_text(dump_card_text(tagged), encoding="utf-8")

    shown = yaml.safe_load(user_card_text(card_dir / "card.yaml"))
    assert "tags" not in shown and "playbooks" not in shown
    pack = build_pack(card_dir, card_id=card.id, version=card.version, stage_a=None, answers=[], audit=[])
    with zipfile.ZipFile(io.BytesIO(pack)) as z:
        packed = yaml.safe_load(z.read("card.yaml"))
    assert "tags" not in packed and "playbooks" not in packed
    assert packed["conditions"] == shown["conditions"]


def test_an_untagged_card_is_packed_byte_for_byte(tmp_path):
    path = REPO / "cards" / "rf_cash_structuring" / "card.yaml"
    assert user_card_text(path) == path.read_text(encoding="utf-8")
