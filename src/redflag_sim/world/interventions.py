"""Normal models, interventions, and turning both into postings at build time."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from redflag_sim.world.codes import BRANCH_CHANNELS
from redflag_sim.world.core import WorldInvariantError
from redflag_sim.world.institution import posting_problem
from redflag_sim.world.rules import Rule, RuleContext

if TYPE_CHECKING:
    from redflag_sim.world.core import Account, Customer, Transaction, World


class InterventionConflict(WorldInvariantError):
    """Two interventions change the same rule for the same customer incompatibly."""


@dataclass(frozen=True)
class NormalModel:
    customer: Customer
    account: Account
    start: date
    end: date
    rules: tuple[Rule, ...]


@dataclass(frozen=True)
class Intervention:
    customer: Customer
    account: Account
    window: tuple[date, date]
    rule: Rule
    replace: str | None
    evidence: str | None
    name: str
    #: The settings the script says it used (variation dimension -> value), exported
    #: to ``answer/settings.json`` and compared with what was actually built.
    settings: dict[str, Any] = field(default_factory=dict)


def check_conflicts(existing: list[Intervention], new: Intervention) -> None:
    for other in existing:
        if other.customer.customer_id != new.customer.customer_id:
            continue
        if other.name == new.name:
            raise InterventionConflict(
                f"customer {new.customer.handle} already has an intervention named "
                f"{new.name!r}; pass a distinct name="
            )
        overlaps = other.window[0] <= new.window[1] and new.window[0] <= other.window[1]
        if new.replace is not None and other.replace == new.replace and overlaps:
            raise InterventionConflict(
                f"interventions {other.name!r} and {new.name!r} both replace rule "
                f"{new.replace!r} for customer {new.customer.handle} in overlapping windows "
                f"{other.window} and {new.window}"
            )


def _months(start: date, end: date) -> list[tuple[date, date]]:
    months = []
    first = start.replace(day=1)
    while first <= end:
        nxt = first.replace(year=first.year + 1, month=1) if first.month == 12 else first.replace(month=first.month + 1)
        months.append((first, date.fromordinal(nxt.toordinal() - 1)))
        first = nxt
    return months


def generate_postings(
    world: World, normal_models: list[NormalModel], interventions: list[Intervention]
) -> list[Transaction]:
    """Run every normal-model rule month by month, drop what interventions replace, add interventions.

    Normal-model postings the institution profile forbids are dropped (deterministically);
    intervention postings never are (they fail at post time or in ``build()``).
    """
    background: list[Transaction] = []
    postings: list[Transaction] = []
    for model in normal_models:
        handle = model.customer.handle
        accounts = tuple(world.accounts_of(model.customer))
        replaced: dict[str, list[tuple[date, date]]] = {}
        for iv in interventions:
            if iv.customer.customer_id == model.customer.customer_id and iv.replace:
                replaced.setdefault(iv.replace, []).append(iv.window)
        for month_start, month_end in _months(model.start, model.end):
            for rule in model.rules:
                ctx = RuleContext(
                    world=world, customer=model.customer, account=model.account,
                    accounts=accounts, start=month_start, end=month_end,
                    scope=f"{handle}/{month_start:%Y-%m}/{rule.name}",
                    stable_scope=f"{handle}/{rule.name}",
                    check_open_date=False, enforce_institution=False,
                )
                for txn in rule.propose(ctx):
                    day = txn.ts.date()
                    if not model.start <= day <= model.end:
                        continue
                    if any(w0 <= day <= w1 for w0, w1 in replaced.get(rule.name, ())):
                        continue
                    background.append(txn)
    for iv in interventions:
        w0, w1 = iv.window
        ctx = RuleContext(
            world=world, customer=iv.customer, account=iv.account,
            accounts=tuple(world.accounts_of(iv.customer)), start=w0, end=w1,
            scope=f"{iv.customer.handle}/iv/{iv.name}",
            stable_scope=f"{iv.customer.handle}/iv/{iv.name}",
            evidence=iv.evidence,
        )
        for txn in iv.rule.propose(ctx):
            if not w0 <= txn.ts.date() <= w1:
                raise WorldInvariantError(
                    f"intervention {iv.name!r} posted on {txn.ts.date()}, outside its window "
                    f"{w0}..{w1} ({txn.key})"
                )
            postings.append(txn)
    return postings + _within_profile(world, background, [*world.manual_postings, *postings])


def _within_profile(world: World, background: list[Transaction], fixed: list[Transaction]) -> list[Transaction]:
    """The background postings the institution profile allows, in ``(ts, key)`` order.

    ``fixed`` postings (the script's own and the interventions') take each account's daily
    room first, so background activity yields to the planted pattern.
    """
    profile = world.institution
    owner_type = {a.account_id: world.customer_of(a).type for a in world.accounts}
    used: dict[tuple[str, date, str], Decimal] = {}
    for txn in fixed:
        key = (txn.account_id, txn.ts.date(), txn.code)
        used[key] = used.get(key, Decimal(0)) + txn.amount
    kept = []
    for txn in sorted(background, key=lambda t: (t.ts, t.key)):
        ctype = owner_type[txn.account_id]
        if posting_problem(profile, txn.code, txn.amount, txn.ts, ctype,
                           branch_channel=txn.channel in BRANCH_CHANNELS):
            continue
        cap = profile.limit(txn.code, ctype).daily
        key = (txn.account_id, txn.ts.date(), txn.code)
        total = used.get(key, Decimal(0)) + txn.amount
        if cap is not None and total > cap:
            continue
        used[key] = total
        kept.append(txn)
    return kept
