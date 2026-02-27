from __future__ import annotations

import pytest

from src.tools.entities import create_accounts, create_entities


ENTITY_SPECS = [
    {"type": "Person", "role": "originator"},
    {"type": "Company", "role": "shell"},
]

ACCOUNT_SPECS = [
    {"account_type": "checking", "currency": "USD"},
    {"account_type": "business_checking", "currency": "USD"},
]


def test_create_entities_is_deterministic() -> None:
    first = create_entities(ENTITY_SPECS, seed=42)
    second = create_entities(ENTITY_SPECS, seed=42)

    assert first == second
    assert {entity["id"] for entity in first} == {"ent_0001", "ent_0002"}


def test_create_accounts_links_to_entities() -> None:
    entities = create_entities(ENTITY_SPECS, seed=11)
    entity_ids = [entity["id"] for entity in entities]

    accounts = create_accounts(entity_ids, ACCOUNT_SPECS, seed=11)

    assert [account["owner_id"] for account in accounts] == entity_ids
    assert create_accounts(entity_ids, ACCOUNT_SPECS, seed=11) == accounts


def test_create_accounts_requires_entity_ids() -> None:
    with pytest.raises(ValueError):
        create_accounts([], ACCOUNT_SPECS, seed=3)
