"""Synthetic entity and account generation tools."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np
from faker import Faker


def _build_faker(seed: int | None) -> Faker:
    faker = Faker("en_US")
    if seed is not None:
        faker.seed_instance(seed)
    return faker


def create_entities(
    specs: list[dict[str, Any]],
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Create synthetic entities with deterministic IDs and seeded Faker fields."""
    faker = _build_faker(seed)
    rng = np.random.default_rng(seed)
    base_created_at = datetime(2024, 1, 1, tzinfo=UTC)

    entities: list[dict[str, Any]] = []
    for index, spec in enumerate(specs):
        entity_type = str(spec.get("type", "Person"))
        role = spec.get("role")
        attributes = dict(spec.get("attributes", {}))

        if entity_type.lower() == "person":
            display_name = faker.name()
        elif entity_type.lower() == "company":
            display_name = faker.company()
        elif entity_type.lower() == "trust":
            display_name = f"{faker.last_name()} Trust"
        else:
            display_name = faker.company()

        created_offset_days = int(rng.integers(0, 3650))
        created_at = base_created_at.replace() + timedelta(days=created_offset_days)

        entities.append(
            {
                "id": f"ent_{index + 1:04d}",
                "type": entity_type,
                "name": display_name,
                "role": role,
                "attributes": attributes,
                "created_at": created_at.isoformat().replace("+00:00", "Z"),
            }
        )

    return entities


def _format_account_number(rng: np.random.Generator) -> str:
    chunks = [f"{int(rng.integers(0, 10_000)):04d}" for _ in range(3)]
    return "-".join(chunks)


def create_accounts(
    entity_ids: list[str],
    specs: list[dict[str, Any]],
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Create deterministic synthetic accounts linked to entities."""
    if not entity_ids:
        raise ValueError("entity_ids must contain at least one entity id")

    faker = _build_faker(seed)
    rng = np.random.default_rng(seed)
    accounts: list[dict[str, Any]] = []

    for index, spec in enumerate(specs):
        owner_id = entity_ids[index % len(entity_ids)]
        account_type = str(spec.get("account_type", "checking"))
        currency = str(spec.get("currency", "USD"))

        opened_date = faker.date_between_dates(
            date_start=date(2016, 1, 1),
            date_end=date(2026, 1, 1),
        ).isoformat()

        accounts.append(
            {
                "id": f"acct_{index + 1:04d}",
                "owner_id": owner_id,
                "account_type": account_type,
                "currency": currency,
                "account_number": _format_account_number(rng),
                "institution": faker.company(),
                "opened_date": opened_date,
                "attributes": dict(spec.get("attributes", {})),
            }
        )

    return accounts
