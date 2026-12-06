"""Deterministic world core: customers, accounts, postings and invariants.

Postings are collected first and applied in timestamp order on ``build()``, so
balance checks see true chronology whatever order the script made its calls in.
Every random value (IDs, names, branches) comes from a named draw.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from redflag_sim.world.codes import BRANCH_CHANNELS, CODES, Direction
from redflag_sim.world.draws import Choice, Distribution, Draws
from redflag_sim.world.institution import (
    CUSTOMER_TYPES,
    Profile,
    daily_problems,
    posting_problem,
)
from redflag_sim.world.money import to_cents

if TYPE_CHECKING:
    from redflag_sim.segments.truth import TrueProfile
    from redflag_sim.world.interventions import Intervention, NormalModel
    from redflag_sim.world.rules import Rule

CURRENCY = "USD"

#: The profile ``World()`` uses when none is passed; set by the sandbox drivers.
_ACTIVE_PROFILE: Profile | None = None


def use_institution(profile: Profile | None) -> None:
    """Make ``profile`` the one new worlds use when none is passed (``None``: the default)."""
    global _ACTIVE_PROFILE
    _ACTIVE_PROFILE = profile


def use_institution_file(path: Path | str) -> None:
    """Load the profile JSON the runner supplied (``inputs/institution.json``), if there is one."""
    source = Path(path)
    if not source.is_file():
        use_institution(None)
        return
    use_institution(Profile.from_dict(json.loads(source.read_text(encoding="utf-8"))))


def active_institution() -> Profile:
    return _ACTIVE_PROFILE or Profile.default()


#: The slot's true profiles the runner pinned (``inputs/profiles.json``); set by the sandbox driver.
_SLOT_PROFILES: tuple[TrueProfile, ...] = ()


def use_slot_profiles(source: Path | str | Sequence[Mapping[str, Any]] | None) -> None:
    """Pin the slot's true profiles for new worlds: the runner's JSON file (if it exists) or a list.

    With profiles pinned, ``World.add_profiled_customer`` takes an index into them (each once).
    ``None``, an empty list or a missing file pins none.
    """
    from redflag_sim.segments.truth import TrueProfile, TrueProfileError

    global _SLOT_PROFILES
    if source is None:
        raw: Sequence[Mapping[str, Any]] = ()
    elif isinstance(source, str | Path):
        path = Path(source)
        raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else ()
    else:
        raw = source
    try:
        _SLOT_PROFILES = tuple(TrueProfile.from_dict(p) for p in raw)
    except (TrueProfileError, TypeError, ValueError) as exc:
        raise WorldInvariantError(f"the pinned slot profiles are malformed: {exc}") from None


#: The segment profile a card's positive is replayed under (``inputs/normal_override.json``,
#: R96); set by the sandbox driver. ``None``: no override (every build outside the segment check).
_NORMAL_OVERRIDE: TrueProfile | None = None
#: Which customer the override is for: its position in creation order (``world.customers``).
#: ``None``: the first customer given a normal model.
_NORMAL_OVERRIDE_TARGET: int | None = None


def use_normal_override(source: Path | str | Mapping[str, Any] | TrueProfile | None) -> None:
    """Replay a positive with a segment's ordinary activity around it (R96).

    ``source`` is ``{"profile": <true profile>, "customer": n}`` (the segment check's form):
    while it is set, the ``n``-th customer a new world creates (0-based, creation order; the
    positive's *evidence owner*, found by the parent from a build without the override) gets
    ``rules_for(profile)`` when it is given a normal model, instead of the rules the script
    passes. A bare true profile targets the first customer given a normal model. Other
    customers keep their own rules. ``None`` or a missing file sets none.
    """
    from redflag_sim.segments.truth import TrueProfile, TrueProfileError

    global _NORMAL_OVERRIDE, _NORMAL_OVERRIDE_TARGET
    _NORMAL_OVERRIDE_TARGET = None
    if source is None or isinstance(source, TrueProfile):
        _NORMAL_OVERRIDE = source
        return
    if isinstance(source, str | Path):
        path = Path(source)
        if not path.is_file():
            _NORMAL_OVERRIDE = None
            return
        source = json.loads(path.read_text(encoding="utf-8"))
    try:
        if isinstance(source, Mapping) and "profile" in source:
            target = source.get("customer")
            if target is not None and (isinstance(target, bool) or not isinstance(target, int) or target < 0):
                raise ValueError(f"customer must be a customer's position (0, 1, ...), got {target!r}")
            _NORMAL_OVERRIDE = TrueProfile.from_dict(source["profile"])
            _NORMAL_OVERRIDE_TARGET = target
        else:
            _NORMAL_OVERRIDE = TrueProfile.from_dict(source)
    except (TrueProfileError, TypeError, ValueError) as exc:
        _NORMAL_OVERRIDE = None
        raise WorldInvariantError(f"the normal-activity override is malformed: {exc}") from None


#: The institution's branch network, as (city, state). IDs are drawn per world.
BRANCH_LOCATIONS: tuple[tuple[str, str], ...] = (
    ("New York", "NY"),
    ("Brooklyn", "NY"),
    ("Newark", "NJ"),
    ("Philadelphia", "PA"),
    ("Chicago", "IL"),
    ("Houston", "TX"),
    ("Dallas", "TX"),
    ("Phoenix", "AZ"),
    ("Los Angeles", "CA"),
    ("San Diego", "CA"),
    ("Miami", "FL"),
    ("Atlanta", "GA"),
)


class WorldInvariantError(ValueError):
    """A script asked the world to do something a real ledger would not allow."""


@dataclass(frozen=True)
class Branch:
    branch_id: str
    city: str
    state: str
    country: str = "US"


@dataclass(frozen=True)
class Customer:
    customer_id: str
    handle: str
    type: str
    name: str
    occupation_or_industry: str
    onboarded_date: date
    country: str
    expected_monthly_volume: Decimal | None
    segment: str


@dataclass(frozen=True)
class Account:
    account_id: str
    customer_id: str
    handle: str
    product: str
    opened_date: date
    opening_balance: Decimal
    currency: str
    branch_id: str
    allow_overdraft: bool = False


@dataclass(frozen=True)
class Transaction:
    txn_id: str
    account_id: str
    ts: datetime
    direction: Direction
    amount: Decimal
    currency: str
    code: str
    channel: str
    counterparty_name: str | None = None
    counterparty_account: str | None = None
    counterparty_country: str | None = None
    branch_id: str | None = None
    memo: str | None = None
    # Not observable: the draw scope that produced this posting, and its evidence tag.
    key: str = ""
    evidence: str | None = None


def to_date(raw: date | str) -> date:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    return date.fromisoformat(raw)


def to_datetime(raw: datetime | date | str) -> datetime:
    if isinstance(raw, datetime):
        value = raw
    elif isinstance(raw, date):
        value = datetime.combine(raw, time())
    else:
        value = datetime.fromisoformat(raw)
    if value.tzinfo is not None:
        raise WorldInvariantError(f"timestamps are naive local time; got {raw!r}")
    return value.replace(microsecond=0)


def _json_settings(settings: dict[str, Any] | None) -> dict[str, Any]:
    """A JSON-safe copy of an intervention's settings."""
    if not settings:
        return {}
    if not isinstance(settings, dict) or not all(isinstance(k, str) for k in settings):
        raise WorldInvariantError(f"settings must be a dict with string keys, got {settings!r}")
    try:
        return json.loads(json.dumps(settings, default=_json_default))
    except (TypeError, ValueError) as exc:
        raise WorldInvariantError(f"settings must be JSON values: {exc}") from None


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date | datetime | time):
        return value.isoformat()
    raise TypeError(f"{type(value).__name__} is not a JSON value")


def evidence_tag(evidence: bool | str | None) -> str | None:
    if evidence is True:
        return "evidence"
    if not evidence:
        return None
    return str(evidence)


class World:
    """An in-memory bank: customers, accounts and an append-only ledger."""

    def __init__(self, seed: int, branch_seed: int | None = None, institution: Profile | None = None) -> None:
        """``branch_seed`` draws the branch IDs from a seed of their own, so every world of a
        Stage B run shares one branch table (default: the world seed, as before).

        ``institution`` is for trusted callers and tests. Scripts get the profile from the
        sandbox driver (``use_institution``); without either, the default profile applies.
        """
        self.seed = seed
        self.branch_seed = branch_seed
        self.institution: Profile = institution or active_institution()
        self.draws = Draws(seed)
        branch_draws = self.draws if branch_seed is None else Draws(branch_seed)
        self.branches: list[Branch] = [
            Branch(branch_draws.token(f"branch/{city}/{state}/id", 6), city, state)
            for city, state in BRANCH_LOCATIONS
        ]
        self._branches_by_id = {b.branch_id: b for b in self.branches}
        self.customers: list[Customer] = []
        self._customers_by_id: dict[str, Customer] = {}
        self.accounts: list[Account] = []
        self._accounts_by_customer: dict[str, list[Account]] = {}
        self._postings: list[Transaction] = []
        self._manual_count = 0
        self._normal_models: list[NormalModel] = []
        self._interventions: list[Intervention] = []
        self._ledger: list[Transaction] | None = None
        self._balances: dict[str, Decimal] = {}
        #: customer_id -> the true profile its everyday activity was generated from (answer key only).
        self.true_profiles: dict[str, TrueProfile] = {}
        #: The slot profiles pinned when this world was made, and the indices already used.
        self.slot_profiles: tuple[TrueProfile, ...] = _SLOT_PROFILES
        self._used_slot_profiles: set[int] = set()
        #: The override the planted customer's normal model follows (R96), and that customer once chosen.
        self.normal_override: TrueProfile | None = _NORMAL_OVERRIDE
        self.normal_override_target: int | None = _NORMAL_OVERRIDE_TARGET
        self._override_customer: str | None = None

    # ----------------------------------------------------------------- draws
    def draw(self, name: str, dist: Distribution) -> Any:
        return self.draws.draw(name, dist)

    # ------------------------------------------------------------- branches
    def branch(self, branch_id: str) -> Branch:
        try:
            return self._branches_by_id[branch_id]
        except KeyError:
            raise WorldInvariantError(f"unknown branch {branch_id!r}") from None

    def branches_in(self, state: str) -> list[Branch]:
        return [b for b in self.branches if b.state == state]

    # ------------------------------------------------------------- entities
    def add_customer(
        self,
        *,
        occupation: str,
        onboarded: date | str,
        type: str = "individual",
        name: str | None = None,
        country: str = "US",
        expected_monthly_volume: float | None = None,
        segment: str = "retail",
    ) -> Customer:
        if type not in CUSTOMER_TYPES:
            raise WorldInvariantError(
                f"customer type must be {' or '.join(CUSTOMER_TYPES)}, got {type!r}"
            )
        handle = f"c{len(self.customers)}"
        if name is None:
            fake = self.draws.fake(f"{handle}/name")
            name = fake.name() if type == "individual" else fake.company()
        customer = Customer(
            customer_id=self.draws.token(f"{handle}/id", 10),
            handle=handle,
            type=type,
            name=name,
            occupation_or_industry=occupation,
            onboarded_date=to_date(onboarded),
            country=country,
            expected_monthly_volume=(
                None if expected_monthly_volume is None else to_cents(expected_monthly_volume)
            ),
            segment=segment,
        )
        self.customers.append(customer)
        self._customers_by_id[customer.customer_id] = customer
        self._accounts_by_customer[customer.customer_id] = []
        self._invalidate()
        return customer

    def open_account(
        self,
        customer: Customer,
        *,
        opened: date | str,
        opening_balance: float | Decimal = 0,
        product: str = "checking",
        branch_id: str | None = None,
        allow_overdraft: bool = False,
    ) -> Account:
        opened_date = to_date(opened)
        if opened_date < customer.onboarded_date:
            raise WorldInvariantError(
                f"account opened {opened_date} before customer {customer.handle} was "
                f"onboarded ({customer.onboarded_date})"
            )
        balance = to_cents(opening_balance)
        if balance < 0:
            raise WorldInvariantError(f"opening balance must be >= 0, got {balance}")
        own = self._accounts_by_customer[customer.customer_id]
        handle = f"{customer.handle}/a{len(own)}"
        if branch_id is None:
            branch_id = self.draw(f"{handle}/branch", Choice([b.branch_id for b in self.branches]))
        else:
            self.branch(branch_id)
        account = Account(
            account_id=self.draws.token(f"{handle}/id", 12),
            customer_id=customer.customer_id,
            handle=handle,
            product=product,
            opened_date=opened_date,
            opening_balance=balance,
            currency=CURRENCY,
            branch_id=branch_id,
            allow_overdraft=allow_overdraft,
        )
        self.accounts.append(account)
        own.append(account)
        self._invalidate()
        return account

    def add_profiled_customer(
        self,
        profile: int | TrueProfile | Mapping[str, Any],
        *,
        history_start: date | str,
        end: date | str,
    ) -> Customer:
        """Add a customer whose everyday activity follows a true profile (R91, R91a).

        ``profile`` is an index into the slot profiles pinned for this build (episode scripts:
        ``world.add_profiled_customer(0, history_start=..., end=...)``; each index once), or, on
        the trusted path, a ``TrueProfile`` or its dict. While slot profiles are pinned, a
        profile passed whole must equal an unused pinned one.

        The customer gets the profile's declared fields (never its exact figures), one account
        opened on or before ``history_start`` with the profile's opening balance, and the
        profile's rules from ``history_start`` to ``end``. The profile is recorded in
        ``true_profiles`` (exported to the answer key only).
        """
        from redflag_sim.segments.activity import declared_fields, rules_for

        true = self._resolve_profile(profile)
        start, end_date = to_date(history_start), to_date(end)
        if end_date < start:
            raise WorldInvariantError(f"profiled history ends before it starts: {start}..{end_date}")
        business = true.customer_type == "business"
        years = float(true.facts.get("years_trading" if business else "years_as_customer", 1.0))
        onboarded = start - timedelta(days=max(1, round(years * 365.25)))
        declared = declared_fields(true)
        customer = self.add_customer(
            occupation=declared["occupation"], onboarded=onboarded, type=true.customer_type,
            expected_monthly_volume=declared["expected_monthly_volume"], segment=true.segment_id,
        )
        open_after = int(self.draw(f"{customer.handle}/open_after_days", Choice(range(22))))
        self.open_account(
            customer, opened=min(start, onboarded + timedelta(days=open_after)),
            opening_balance=float(true.facts["opening_balance"]),
            product="business_checking" if business else "checking",
        )
        self.apply_normal_model(customer, start=start, end=end_date, rules=rules_for(true))
        self.true_profiles[customer.customer_id] = true
        return customer

    def _resolve_profile(self, profile: int | TrueProfile | Mapping[str, Any]) -> TrueProfile:
        """The profile to build from; refuses malformed or already-used profiles."""
        from redflag_sim.segments.truth import TrueProfile

        pinned = self.slot_profiles
        if isinstance(profile, int) and not isinstance(profile, bool):
            if not pinned:
                raise WorldInvariantError(
                    f"no slot profiles are pinned for this build, so there is no profile {profile}")
            if not 0 <= profile < len(pinned):
                raise WorldInvariantError(
                    f"slot profile {profile} does not exist: this slot has {len(pinned)} "
                    f"(0 to {len(pinned) - 1})")
            if profile in self._used_slot_profiles:
                raise WorldInvariantError(
                    f"slot profile {profile} is already used by another customer; each slot profile makes "
                    "exactly one customer")
            self._used_slot_profiles.add(profile)
            return pinned[profile]
        if isinstance(profile, TrueProfile):
            true = profile
        elif isinstance(profile, Mapping):
            try:
                true = TrueProfile.from_dict(profile)
            except (TypeError, ValueError) as exc:
                raise WorldInvariantError(f"not a valid true profile: {exc}") from None
        else:
            raise WorldInvariantError(
                f"a true profile must be a slot profile index, a TrueProfile or a mapping, got {type(profile).__name__}")
        if pinned:
            free = [i for i, p in enumerate(pinned)
                    if i not in self._used_slot_profiles and p.to_dict() == true.to_dict()]
            if not free:
                raise WorldInvariantError(
                    "this build's customers must come from the slot's profiles: pass an unused profile's index "
                    "(world.add_profiled_customer(n, history_start=..., end=...))")
            self._used_slot_profiles.add(free[0])
            return pinned[free[0]]
        if any(p.profile_id == true.profile_id for p in self.true_profiles.values()):
            raise WorldInvariantError(f"true profile {true.profile_id} is already used by a customer in this world")
        return true

    def accounts_of(self, customer: Customer) -> list[Account]:
        return list(self._accounts_by_customer[customer.customer_id])

    def customer_of(self, account: Account) -> Customer:
        return self._customers_by_id[account.customer_id]

    # ------------------------------------------------------------- postings
    def make_posting(
        self,
        account: Account,
        direction: Direction,
        code: str,
        amount: float | Decimal | str,
        ts: datetime | str,
        *,
        key: str,
        counterparty_name: str | None = None,
        counterparty_account: str | None = None,
        counterparty_country: str | None = None,
        branch_id: str | None = None,
        memo: str | None = None,
        evidence: bool | str | None = None,
        check_open_date: bool = True,
        enforce_institution: bool = True,
    ) -> Transaction:
        """Validate one posting without adding it to the ledger.

        ``check_open_date=False`` is for normal-model rules, which propose a whole
        month and are then filtered to the model's range (which starts on or after
        the account's open date). ``enforce_institution=False`` is for normal-model
        rules too: postings the institution profile forbids are dropped afterwards
        (``interventions.generate_postings``) instead of failing the build.
        """
        spec = CODES.get(code)
        if spec is None:
            raise WorldInvariantError(f"unknown transaction code {code!r} ({key})")
        if spec.direction != direction:
            raise WorldInvariantError(
                f"direction {direction!r} does not match code {code} ({spec.direction}) ({key})"
            )
        value = to_cents(amount)
        if value <= 0:
            raise WorldInvariantError(f"amount must be > 0 after rounding, got {value} ({key})")
        when = to_datetime(ts)
        if check_open_date and when.date() < account.opened_date:
            raise WorldInvariantError(
                f"posting on {when.date()} is before account {account.handle} opened "
                f"({account.opened_date}) ({key})"
            )
        at_branch = spec.channel in BRANCH_CHANNELS
        if at_branch:
            branch_id = branch_id or account.branch_id
            self.branch(branch_id)
        elif branch_id is not None:
            raise WorldInvariantError(f"{code} is not a branch channel; branch_id must be empty ({key})")
        if enforce_institution:
            problem = posting_problem(
                self.institution, code, value, when, self.customer_of(account).type, branch_channel=at_branch
            )
            if problem:
                raise WorldInvariantError(f"{problem} ({key})")
        return Transaction(
            txn_id=self.draws.token(f"{key}/txn_id", 14),
            account_id=account.account_id,
            ts=when,
            direction=direction,
            amount=value,
            currency=account.currency,
            code=code,
            channel=spec.channel,
            counterparty_name=counterparty_name,
            counterparty_account=counterparty_account,
            counterparty_country=counterparty_country,
            branch_id=branch_id,
            memo=memo,
            key=key,
            evidence=evidence_tag(evidence),
        )

    def post(
        self,
        account: Account,
        direction: Direction,
        code: str,
        amount: float | Decimal | str,
        ts: datetime | str,
        *,
        key: str | None = None,
        **details: Any,
    ) -> Transaction:
        """Add one posting. Balance checks happen on ``build()``, in time order.

        ``key`` names the posting's draw scope (its txn_id derives from it). Pass a
        stable key when the posting should keep its ID under counterfactual replay;
        otherwise ``manual/<n>`` is used.
        """
        if key is None:
            key = f"manual/{self._manual_count}"
            self._manual_count += 1
        txn = self.make_posting(account, direction, code, amount, ts, key=key, **details)
        self._postings.append(txn)
        self._invalidate()
        return txn

    def transfer(
        self,
        src: Account,
        dst: Account,
        amount: float | Decimal | str,
        ts: datetime | str,
        *,
        code_out: str = "INTERNAL_TRANSFER_OUT",
        code_in: str = "INTERNAL_TRANSFER_IN",
        key: str | None = None,
        memo: str | None = None,
        evidence: bool | str | None = None,
    ) -> tuple[Transaction, Transaction]:
        """Move money between two accounts in this world, both legs at the same time."""
        if key is None:
            key = f"manual/{self._manual_count}"
            self._manual_count += 1
        src_owner = self.customer_of(src)
        dst_owner = self.customer_of(dst)
        out_txn = self.make_posting(
            src, "debit", code_out, amount, ts, key=f"{key}/out", memo=memo, evidence=evidence,
            counterparty_name=dst_owner.name, counterparty_account=dst.account_id,
            counterparty_country=dst_owner.country,
        )
        in_txn = self.make_posting(
            dst, "credit", code_in, amount, ts, key=f"{key}/in", memo=memo, evidence=evidence,
            counterparty_name=src_owner.name, counterparty_account=src.account_id,
            counterparty_country=src_owner.country,
        )
        self._postings.extend([out_txn, in_txn])
        self._invalidate()
        return out_txn, in_txn

    # ------------------------------------------------ normal model + interventions
    def apply_normal_model(
        self,
        customer: Customer,
        *,
        start: date | str,
        end: date | str,
        rules: Iterable[Rule] | None = None,
        account: Account | None = None,
    ) -> None:
        """Attach everyday-activity rules to a customer; postings appear on ``build()``."""
        from redflag_sim.world.interventions import NormalModel
        from redflag_sim.world.rules import DEFAULT_RETAIL_RULES

        account = account or self._primary_account(customer)
        self._check_owner(customer, account)
        start_date, end_date = to_date(start), to_date(end)
        if end_date < start_date:
            raise WorldInvariantError(f"normal model ends before it starts: {start_date}..{end_date}")
        if start_date < account.opened_date:
            raise WorldInvariantError(
                f"normal model starts {start_date}, before account {account.handle} opened "
                f"({account.opened_date})"
            )
        if any(m.customer.customer_id == customer.customer_id for m in self._normal_models):
            raise WorldInvariantError(f"customer {customer.handle} already has a normal model")
        if self.normal_override is not None and self._override_customer is None and self._override_target(customer):
            from redflag_sim.segments.activity import rules_for

            self._override_customer = customer.customer_id
            rules = rules_for(self.normal_override)
        rule_list = tuple(DEFAULT_RETAIL_RULES if rules is None else rules)
        names = [r.name for r in rule_list]
        if len(names) != len(set(names)):
            raise WorldInvariantError(f"normal-model rule names must be unique: {names}")
        self._normal_models.append(NormalModel(customer, account, start_date, end_date, rule_list))
        self._invalidate()

    def _override_target(self, customer: Customer) -> bool:
        target = self.normal_override_target
        if target is None:
            return True
        return target < len(self.customers) and self.customers[target].customer_id == customer.customer_id

    def intervene(
        self,
        customer: Customer,
        *,
        window: tuple[date | str, date | str],
        rule: Rule,
        replace: str | None = None,
        evidence: bool | str = True,
        name: str | None = None,
        account: Account | None = None,
        settings: dict[str, Any] | None = None,
    ) -> None:
        """Apply red-flag behavior to a customer for a window.

        ``replace`` suspends that normal-model rule inside the window; ``rule`` adds
        the new behavior, and its postings carry ``evidence`` as their tag.
        ``settings`` records the variation settings the script used (JSON values).
        """
        from redflag_sim.world.interventions import Intervention, check_conflicts

        w0, w1 = to_date(window[0]), to_date(window[1])
        if w1 < w0:
            raise WorldInvariantError(f"window ends before it starts: {w0}..{w1}")
        if replace is not None:
            model_rules = [
                r.name
                for m in self._normal_models
                if m.customer.customer_id == customer.customer_id
                for r in m.rules
            ]
            if replace not in model_rules:
                raise WorldInvariantError(
                    f"no normal rule {replace!r} for customer {customer.handle}; "
                    f"rules: {model_rules}"
                )
        account = account or self._primary_account(customer)
        self._check_owner(customer, account)
        intervention = Intervention(
            customer=customer,
            account=account,
            window=(w0, w1),
            rule=rule,
            replace=replace,
            evidence=evidence_tag(evidence),
            name=name or rule.name,
            settings=_json_settings(settings),
        )
        check_conflicts(self._interventions, intervention)
        self._interventions.append(intervention)
        self._invalidate()

    @property
    def manual_postings(self) -> list[Transaction]:
        """Postings the script made itself (``post``/``transfer``)."""
        return list(self._postings)

    @property
    def interventions(self) -> list[Intervention]:
        return list(self._interventions)

    @staticmethod
    def _check_owner(customer: Customer, account: Account) -> None:
        if account.customer_id != customer.customer_id:
            raise WorldInvariantError(
                f"account {account.handle} does not belong to customer {customer.handle}"
            )

    def _primary_account(self, customer: Customer) -> Account:
        own = self._accounts_by_customer[customer.customer_id]
        if not own:
            raise WorldInvariantError(f"customer {customer.handle} has no account")
        return own[0]

    # ---------------------------------------------------------------- build
    def _generated_postings(self) -> Iterable[Transaction]:
        """Postings produced by normal-model rules and interventions."""
        from redflag_sim.world.interventions import generate_postings

        return generate_postings(self, self._normal_models, self._interventions)

    def build(self) -> list[Transaction]:
        """Apply all postings in timestamp order and check the ledger invariants."""
        if self._ledger is not None:
            return self._ledger
        postings = [*self._postings, *self._generated_postings()]
        ledger = sorted(postings, key=lambda t: (t.ts, t.key))
        seen: set[str] = set()
        for txn in ledger:
            if txn.txn_id in seen:
                raise WorldInvariantError(f"duplicate posting key {txn.key!r}")
            seen.add(txn.txn_id)
        accounts = {a.account_id: a for a in self.accounts}
        owner_type = {a.account_id: self.customer_of(a).type for a in self.accounts}
        problems = daily_problems(
            self.institution,
            ((t.account_id, owner_type[t.account_id], t.code, t.amount, t.ts.date()) for t in ledger),
        )
        if problems:
            raise WorldInvariantError(problems[0])
        balances = {a.account_id: a.opening_balance for a in self.accounts}
        for txn in ledger:
            account = accounts[txn.account_id]
            delta = txn.amount if txn.direction == "credit" else -txn.amount
            balances[txn.account_id] += delta
            if balances[txn.account_id] < 0 and not account.allow_overdraft:
                raise WorldInvariantError(
                    f"overdraft: {txn.code} of {txn.amount} on {txn.ts.isoformat()} takes "
                    f"account {account.handle} to {balances[txn.account_id]} ({txn.key})"
                )
        self._ledger = ledger
        self._balances = balances
        return ledger

    @property
    def ledger(self) -> list[Transaction]:
        return self.build()

    def balance(self, account: Account) -> Decimal:
        self.build()
        return self._balances[account.account_id]

    def _invalidate(self) -> None:
        self._ledger = None
