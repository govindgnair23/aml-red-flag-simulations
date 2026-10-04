"""Read and write card YAML files."""

from __future__ import annotations

import re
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


def dump_card_text(card: Card) -> str:
    """The card as YAML, as written by ``dump_card`` and shown to authors."""
    return yaml.safe_dump(card.to_dict(), sort_keys=False, allow_unicode=True, width=100)


def dump_card(card: Card, path: Path | str) -> None:
    card_path(path).write_text(dump_card_text(card), encoding="utf-8")


def set_status(path: Path | str, status: str) -> Card:
    """Change only the card's ``status:`` line, keeping the rest of the file as written."""
    file = card_path(path)
    card = load_card(file).with_status(status)
    text, count = re.subn(r"(?m)^status:.*$", f"status: {status}", file.read_text(encoding="utf-8"), count=1)
    if count != 1:
        raise CardError(f"{file}: no top-level status line")
    file.write_text(text, encoding="utf-8")
    return card
