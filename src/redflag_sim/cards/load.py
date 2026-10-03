"""Read and write card YAML files."""

from __future__ import annotations

from pathlib import Path

import yaml

from redflag_sim.cards.schema import Card, CardError


def card_path(path: Path | str) -> Path:
    """Accept either a card directory or its ``card.yaml``."""
    p = Path(path)
    return p / "card.yaml" if p.is_dir() else p


def load_card(path: Path | str) -> Card:
    file = card_path(path)
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise CardError(f"{file}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise CardError(f"{file}: expected a mapping at the top level")
    return Card.from_dict(data)


def dump_card(card: Card, path: Path | str) -> None:
    file = card_path(path)
    file.write_text(
        yaml.safe_dump(card.to_dict(), sort_keys=False, allow_unicode=True, width=100),
        encoding="utf-8",
    )
