"""The fixed vocabulary of segment settings and the only words that reach observable columns.

Nothing here comes from a model or a card. Setting keys, labels, industries, occupations and
countries are code; a template can only choose values from them (R85, R87, R89).

Each setting lists the *activity kinds* it generates: transaction codes from
``world.codes.CODES`` plus ``"FOREIGN"`` (activity with a counterparty outside the US). A
setting whose range is entirely zero generates nothing, so a kind is only in play while some
setting that lists it can be above zero (``SegmentTemplate.kinds``). The mapping follows the
codes the default normal-model rules post for the same activity
(``DEFAULT_RETAIL_RULES``, ``DEFAULT_SMALL_BUSINESS_RULES``):

- individual: income arrives as ``PAYROLL`` (as the default ``Salary`` rule posts it), cash income as
  ``CASH_DEPOSIT``, spending on ``CARD_PURCHASE``, cash out at ``ATM_WITHDRAWAL``, housing as
  ``BILL_PAY``, checks as ``CHECK_DEPOSIT``, foreign wires as ``WIRE_IN`` / ``WIRE_OUT`` plus
  ``FOREIGN``;
- business: receipts by channel: ``CASH_DEPOSIT``, ``ACH_CREDIT`` (card settlements) and
  ``CHECK_DEPOSIT`` follow their share settings (revenue itself only sets the scale), payroll and suppliers as ``ACH_DEBIT``, foreign suppliers as
  ``WIRE_OUT`` plus ``FOREIGN``, rent as ``BILL_PAY``.

Shares are stored as fractions from 0 to 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SettingKind = Literal["range", "choice", "countries"]


@dataclass(frozen=True)
class Range:
    """An inclusive range a segment's customers are drawn from."""

    low: float
    high: float

    def __post_init__(self) -> None:
        # whole numbers and floats are the same range, so equality and hashes agree
        object.__setattr__(self, "low", float(self.low))
        object.__setattr__(self, "high", float(self.high))

INDIVIDUAL = "individual"
BUSINESS = "business"
BOTH = frozenset({INDIVIDUAL, BUSINESS})


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    kind: SettingKind
    unit: str
    customer_types: frozenset[str]
    kinds: frozenset[str]
    choices: tuple[str, ...] = ()


def _s(key: str, label: str, kind: SettingKind, unit: str, types: frozenset[str],
       kinds: tuple[str, ...] = (), choices: tuple[str, ...] = ()) -> tuple[str, Setting]:
    return key, Setting(key, label, kind, unit, types, frozenset(kinds), choices)


_IND, _BIZ = frozenset({INDIVIDUAL}), frozenset({BUSINESS})

SETTINGS: dict[str, Setting] = dict([
    # individuals
    _s("monthly_income", "Monthly income", "range", "$", _IND, ("PAYROLL",)),
    _s("income_source", "Income source", "choice", "", _IND,
       choices=("salary", "hourly", "self_employed", "benefits", "pension")),
    _s("cash_income_share", "Share of income received in cash", "range", "% of income by value", _IND,
       ("CASH_DEPOSIT",)),
    _s("card_purchases_per_month", "Card purchases per month", "range", "per month", _IND,
       ("CARD_PURCHASE",)),
    _s("atm_withdrawals_per_month", "ATM withdrawals per month", "range", "per month", _IND,
       ("ATM_WITHDRAWAL",)),
    _s("housing_payment", "Monthly housing payment", "range", "$", _IND, ("BILL_PAY",)),
    _s("check_deposits_per_month", "Check deposits per month", "range", "per month", _IND,
       ("CHECK_DEPOSIT",)),
    _s("foreign_wires_per_year", "Foreign wires per year", "range", "per year", _IND,
       ("WIRE_IN", "WIRE_OUT", "FOREIGN")),
    _s("years_as_customer", "Years as a customer", "range", "years", _IND),
    # businesses
    _s("monthly_revenue", "Monthly revenue", "range", "$", _BIZ),  # scale only; channels come from the shares
    _s("cash_share_of_receipts", "Share of receipts paid in cash", "range", "% of gross receipts by value",
       _BIZ, ("CASH_DEPOSIT",)),
    _s("card_share_of_receipts", "Share of receipts paid by card", "range", "% of gross receipts by value",
       _BIZ, ("ACH_CREDIT",)),
    _s("check_share_of_receipts", "Share of receipts paid by check", "range", "% of gross receipts by value",
       _BIZ, ("CHECK_DEPOSIT",)),
    _s("employees", "Number of employees", "range", "people", _BIZ, ("ACH_DEBIT",)),
    _s("regular_suppliers", "Regular suppliers", "range", "suppliers", _BIZ, ("ACH_DEBIT",)),
    _s("foreign_supplier_share", "Share of supplier payments sent abroad", "range",
       "% of supplier payments by value", _BIZ, ("WIRE_OUT", "FOREIGN")),
    _s("rent", "Monthly rent", "range", "$", _BIZ, ("BILL_PAY",)),
    _s("seasonality", "Seasonality", "choice", "", _BIZ,
       choices=("none", "summer_peak", "winter_peak", "year_end_peak")),
    _s("years_trading", "Years trading", "range", "years", _BIZ),
    # both
    _s("foreign_countries", "Countries of foreign counterparties", "countries", "", BOTH),
])

#: Settings whose values are fractions of a whole (0 to 1).
SHARE_KEYS = frozenset({
    "cash_income_share", "cash_share_of_receipts", "card_share_of_receipts",
    "check_share_of_receipts", "foreign_supplier_share",
})
#: Receipt shares that must fit together inside 100% of gross receipts.
RECEIPT_SHARE_KEYS = ("cash_share_of_receipts", "card_share_of_receipts", "check_share_of_receipts")

#: Payroll per employee per month. Used to check that a business's costs fit its revenue.
PAYROLL_PER_EMPLOYEE = Range(2_800, 4_200)
#: Monthly costs never exceed this share of monthly revenue (or income). A template is valid
#: only if its lowest costs fit under it, so every drawn profile keeps every fact in range.
COST_CAP = 0.85
#: Supplier payments as a share of revenue, for a business with regular suppliers.
SUPPLIER_SPEND = Range(0.15, 0.35)
#: The least an average card purchase costs, and the average ATM withdrawal.
CARD_PURCHASE_FLOOR = 8.0
ATM_MEAN = 96.0
#: An individual's typical foreign wire as a share of monthly income, and the share sent out.
WIRE_AMOUNT = Range(0.05, 0.15)
WIRE_OUT_SHARE = 0.5

INDUSTRIES: tuple[str, ...] = (
    "restaurant", "cafe", "bakery", "hardware store", "grocery store", "pharmacy", "hair salon",
    "dry cleaner", "auto repair", "car wash", "florist", "bookstore", "clothing store",
    "furniture store", "gym", "dental office", "veterinary clinic", "accounting firm",
    "law office", "real estate agency", "construction contractor", "plumbing service",
    "landscaping service", "cleaning service", "print shop", "photography studio",
    "convenience store", "laundromat", "pet shop", "medical clinic",
)

OCCUPATIONS: tuple[str, ...] = (
    "nurse", "teacher", "accountant", "software developer", "electrician", "plumber", "cashier",
    "retail clerk", "waiter", "cook", "truck driver", "mechanic", "carpenter", "librarian",
    "pharmacist", "dental hygienist", "paralegal", "office administrator", "bank teller",
    "security guard", "janitor", "barista", "delivery driver", "warehouse worker", "farmer",
    "engineer", "social worker", "sales representative", "hairdresser", "retired",
)

_ISO_ALPHA2 = (
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV "
    "BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES "
    "ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE "
    "IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY "
    "MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU "
    "NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM "
    "SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE "
    "VG VI VN VU WF WS YE YT ZA ZM ZW"
)
COUNTRIES: tuple[str, ...] = tuple(_ISO_ALPHA2.split())
