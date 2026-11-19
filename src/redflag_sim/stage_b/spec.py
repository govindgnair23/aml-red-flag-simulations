"""The run request and the slots the allocator plans from it (frozen, JSON round-trippable).

A **run spec** says which approved cards to cover, how many episodes, the run period
and the seed. The allocator turns it into **slots**: one per episode, each with its
red flags, their variation settings and windows, the slot's arrangement and timing,
its history start, and its seeds. Nothing here touches the disk.

- ``arrangement``: ``single`` (one flag), ``same_customer`` (every flag on one
  customer's accounts) or ``linked`` (different customers connected by money flow
  the episode creates). Unrelated customers are never a multi-flag slot.
- ``timing``: ``single``, ``sequential`` (windows apart by at least ``min_gap_days``)
  or ``concurrent`` (windows overlap).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

ARRANGEMENTS = ("single", "same_customer", "linked")
TIMINGS = ("single", "sequential", "concurrent")
MAX_FLAGS = 3
#: k (placements per flag) is capped at this when it is derived.
MAX_DEFAULT_K = 3


class SpecError(ValueError):
    """A run spec or slot is malformed."""


def _date(raw: Any) -> date:
    return raw if isinstance(raw, date) else date.fromisoformat(raw)


@dataclass(frozen=True)
class RunSpec:
    run_id: str
    flag_ids: tuple[str, ...]
    n_episodes: int
    period_start: date
    period_end: date
    seed: int
    #: Placements per targeted flag; None derives ``max(1, floor(N * max_flags / targets))``, capped at 3.
    k: int | None = None
    max_flags: int = 2
    #: Multi-flag slots wanted, where N and the cards allow.
    min_multi: int = 2
    background_size: int = 20
    history_months: int = 6

    def __post_init__(self) -> None:
        object.__setattr__(self, "flag_ids", tuple(self.flag_ids))
        if self.n_episodes < 1:
            raise SpecError(f"n_episodes must be at least 1, got {self.n_episodes}")
        if not self.flag_ids:
            raise SpecError("a run needs at least one targeted flag")
        if len(set(self.flag_ids)) != len(self.flag_ids):
            raise SpecError(f"duplicate flag ids in {self.flag_ids}")
        if not 1 <= self.max_flags <= MAX_FLAGS:
            raise SpecError(f"max_flags must be 1..{MAX_FLAGS}, got {self.max_flags}")
        if self.k is not None and self.k < 1:
            raise SpecError(f"k must be at least 1, got {self.k}")
        if self.period_end <= self.period_start:
            raise SpecError(f"the run period ends before it starts: {self.period_start}..{self.period_end}")
        if self.history_months < 0 or self.min_multi < 0 or self.background_size < 0:
            raise SpecError("history_months, min_multi and background_size must be >= 0")

    @property
    def effective_k(self) -> int:
        if self.k is not None:
            return self.k
        return min(MAX_DEFAULT_K, max(1, self.n_episodes * self.max_flags // len(self.flag_ids)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "flag_ids": list(self.flag_ids),
            "n_episodes": self.n_episodes,
            "period_start": self.period_start.isoformat(),
            "period_end": self.period_end.isoformat(),
            "seed": self.seed,
            "k": self.k,
            "max_flags": self.max_flags,
            "min_multi": self.min_multi,
            "background_size": self.background_size,
            "history_months": self.history_months,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunSpec:
        return cls(
            run_id=data["run_id"],
            flag_ids=tuple(data["flag_ids"]),
            n_episodes=int(data["n_episodes"]),
            period_start=_date(data["period_start"]),
            period_end=_date(data["period_end"]),
            seed=int(data["seed"]),
            k=data.get("k"),
            max_flags=int(data.get("max_flags", 2)),
            min_multi=int(data.get("min_multi", 2)),
            background_size=int(data.get("background_size", 20)),
            history_months=int(data.get("history_months", 6)),
        )


@dataclass(frozen=True)
class SlotFlag:
    """One targeted red flag in a slot: its settings and the window its activity must fall in."""

    flag_id: str
    settings: dict[str, Any]
    window_start: date
    window_end: date
    #: Per dimension, the stratum the setting was drawn from: ``[low, high]`` or the allowed values.
    strata: dict[str, list[Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "flag_id": self.flag_id,
            "settings": dict(self.settings),
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "strata": {k: list(v) for k, v in self.strata.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SlotFlag:
        return cls(
            flag_id=data["flag_id"],
            settings=dict(data["settings"]),
            window_start=_date(data["window_start"]),
            window_end=_date(data["window_end"]),
            strata={k: list(v) for k, v in (data.get("strata") or {}).items()},
        )


@dataclass(frozen=True)
class Slot:
    index: int
    flags: tuple[SlotFlag, ...]
    arrangement: str
    timing: str
    history_start: date
    #: The episode's world seed (opaque IDs derive from it).
    seed: int
    #: Shared by every world in the run, so they share one branch table.
    branch_seed: int
    #: For ``sequential`` slots: whole days required between one flag's window and the next.
    min_gap_days: int = 0
    #: The run period's last day; episode activity must not go past it.
    period_end: date | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "flags", tuple(self.flags))
        if self.arrangement not in ARRANGEMENTS:
            raise SpecError(f"unknown arrangement {self.arrangement!r}")
        if self.timing not in TIMINGS:
            raise SpecError(f"unknown timing {self.timing!r}")
        single = len(self.flags) == 1
        if single != (self.arrangement == "single") or single != (self.timing == "single"):
            raise SpecError("arrangement and timing are 'single' exactly when the slot has one flag")

    @property
    def slot_id(self) -> str:
        return f"slot_{self.index:03d}"

    @property
    def flag_ids(self) -> tuple[str, ...]:
        return tuple(f.flag_id for f in self.flags)

    def flag(self, flag_id: str) -> SlotFlag:
        for f in self.flags:
            if f.flag_id == flag_id:
                return f
        raise KeyError(flag_id)

    @property
    def earliest_window(self) -> date:
        return min(f.window_start for f in self.flags)

    @property
    def latest_window(self) -> date:
        return max(f.window_end for f in self.flags)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "slot_id": self.slot_id,
            "flags": [f.to_dict() for f in self.flags],
            "arrangement": self.arrangement,
            "timing": self.timing,
            "history_start": self.history_start.isoformat(),
            "seed": self.seed,
            "branch_seed": self.branch_seed,
            "min_gap_days": self.min_gap_days,
            "period_end": self.period_end.isoformat() if self.period_end else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Slot:
        return cls(
            index=int(data["index"]),
            flags=tuple(SlotFlag.from_dict(f) for f in data["flags"]),
            arrangement=data["arrangement"],
            timing=data["timing"],
            history_start=_date(data["history_start"]),
            seed=int(data["seed"]),
            branch_seed=int(data["branch_seed"]),
            min_gap_days=int(data.get("min_gap_days", 0)),
            period_end=_date(data["period_end"]) if data.get("period_end") else None,
        )


@dataclass(frozen=True)
class Relaxation:
    """A constraint the allocator or the feasibility probe could not meet, named for the report."""

    kind: str  # left_out | under_placed | multi_flag | infeasible_stratum | infeasible_settings | implied_co_occurrence | not_offered | not_available
    detail: str
    flag_id: str | None = None
    slot_index: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "detail": self.detail, "flag_id": self.flag_id, "slot_index": self.slot_index}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Relaxation:
        return cls(data["kind"], data["detail"], data.get("flag_id"), data.get("slot_index"))


@dataclass(frozen=True)
class Allocation:
    slots: tuple[Slot, ...]
    relaxations: tuple[Relaxation, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "slots": [s.to_dict() for s in self.slots],
            "relaxations": [r.to_dict() for r in self.relaxations],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Allocation:
        return cls(
            slots=tuple(Slot.from_dict(s) for s in data["slots"]),
            relaxations=tuple(Relaxation.from_dict(r) for r in data.get("relaxations") or ()),
        )
