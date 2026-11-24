"""Time and cost estimates shown before any job starts (R35).

Tokens come from earlier runs of the same job kind and model when there are any
(the mean of the recorded runs), else from conservative defaults. Cost is tokens
times the price table, which the user edits in Settings. With no price for the
model, the cost is reported as unknown rather than guessed.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Conservative defaults per job kind, before any run has been measured.
DEFAULT_TOKENS = {
    "stage_a": {"input_tokens": 600_000, "output_tokens": 60_000, "minutes": (5, 25)},
    "intake": {"input_tokens": 60_000, "output_tokens": 12_000, "minutes": (1, 5)},  # per red flag
    # Per episode: up to three generator attempts, each an agent session that builds and repairs a script.
    "stage_b": {"input_tokens": 900_000, "output_tokens": 90_000, "minutes": (3, 15)},
}


@dataclass(frozen=True)
class Estimate:
    input_tokens: int
    output_tokens: int
    minutes: tuple[int, int]
    cost_usd: float | None
    basis: str  # "default" | "measured from N runs"

    def describe(self) -> str:
        cost = f"about ${self.cost_usd:,.2f}" if self.cost_usd is not None else "unknown (set prices in Settings)"
        return (f"Expected time {self.minutes[0]}–{self.minutes[1]} minutes; model cost {cost} "
                f"(≈{self.input_tokens:,} input and {self.output_tokens:,} output tokens, {self.basis}).")


def estimate(kind: str, model: str, history: list[dict], prices: dict, *, units: int = 1) -> Estimate:
    """``history``: rows with input_tokens/output_tokens of finished jobs of this kind and model."""
    default = DEFAULT_TOKENS[kind]
    measured = [h for h in history if h.get("input_tokens")]
    if measured:
        tin = sum(h["input_tokens"] for h in measured) // len(measured)
        tout = sum(h.get("output_tokens") or 0 for h in measured) // len(measured)
        basis = f"measured from {len(measured)} run{'s' if len(measured) != 1 else ''}"
    else:
        tin, tout, basis = default["input_tokens"], default["output_tokens"], "default"
    tin, tout = tin * units, tout * units
    lo, hi = default["minutes"]
    price = prices.get(model) or {}
    cost = None
    if price.get("input_per_mtok") is not None and price.get("output_per_mtok") is not None:
        cost = tin / 1e6 * float(price["input_per_mtok"]) + tout / 1e6 * float(price["output_per_mtok"])
    return Estimate(tin, tout, (lo * units, hi * units), cost, basis)
