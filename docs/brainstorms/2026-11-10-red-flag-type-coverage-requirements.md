---
date: 2026-11-10
topic: red-flag-type-coverage
extends: 2026-09-30-episode-synthesis-redesign-requirements.md
---

# Red flag type coverage

## Problem frame

The system must simulate red flags of every type in the user's taxonomy, which sorts red flags by the data needed to simulate them. The taxonomy lives in the user's research vault in `Red_flag_types.md`. Today the observable schema only reaches Types 1A, 1D, 3B and part of 2A and 4A.

These are the tables the system exports today:

- `customers`: id, type, name, occupation_or_industry, onboarded_date, country, expected_monthly_volume
- `accounts`: id, customer, product, opened_date, opening_balance, currency, branch
- `transactions`: id, account, ts, direction, amount, currency, code, channel, counterparty_name / account / country, branch, memo
- `branches`: id, city, state, country

A red flag can only be tested if the evidence for it shows up in data that a transaction monitoring system (TMS) or an investigator would see (R17). So supporting a new type mostly means three things:

1. Widening the observable data contract.
2. Teaching the world core to generate the new data.
3. Teaching triage and the card author the taxonomy.

The detector and generator design (Stages A and B) doesn't change.

## Coverage today and gaps

| Type | Today | What's missing |
|---|---|---|
| 1A Amount-based | Supported | None |
| 1B Data completeness | Partial: counterparty name, account and country, plus memo | Counterparty address and bank. Originator fields on inbound wires. A defined, observable difference between "missing" (null) and "empty" |
| 1C Denomination | No | Per-deposit breakdown of cash by bill denomination |
| 1D Channel/instrument | Supported | Instrument codes for cashier's checks, money orders and crypto-exchange transfers (check the code list) |
| 2A Self-relative | Partial: occupation, expected volume | Income, employer type, business type, residence |
| 2B Peer-relative | No | A peer population in the same dataset: background customers in the same segment and region |
| 2C Assumed persona | No | KYC attributes such as benefits enrollment or an NPO employer |
| 3A Shared attributes | No | Customer address, phone, email; registered agent for entities |
| 3B Network topology | Supported | None |
| 3C Ownership | No | Entity types (LLC, trust), jurisdiction of formation, ownership/control relationships with percentages |
| 4A High-risk jurisdiction | Partial: counterparty_country | A versioned jurisdiction risk list the card refers to |
| 4B Geographic mismatch | Partial: branch location | Customer residence/business location; location of non-branch activity (ATM, card) |
| 5A/5B Temporal | Partial: the normal model generates history | Baselines of 6–24 months at acceptable speed; revenue-proxy activity (card/merchant settlements) for 5B |
| 6 Event-triggered | No | The event itself must be observable |
| 7 Real-world grounded | No | A watchlist to screen against |
| 8 Out of scope | Triage excludes (R17) | Map onto the taxonomy |

## Requirements

**Taxonomy in cards and triage**

- R40. **Each card records its taxonomy type and subtype** (e.g. `type: 2A`). Triage (R17) classifies red flags into the taxonomy instead of the current three buckets:
  - Type 8 means "not observable".
  - Mixed red flags such as TBML are split. The transaction part gets a card; the document part is excluded with a reason, or deferred to R38.
- R41. **Timeframes come from the type.** Each card carries its timeframe as phases, e.g. `baseline_weeks` and `anomaly_weeks` for 2 and 5, or `pre_event_weeks` and `post_event_weeks` for 6. The defaults and allowed ranges come from the taxonomy table. The card author proposes values, and the user confirms them through the same structured questions as other parameters (R18).

**Observable data contract**

- R42. **The observable schema becomes core tables plus optional extension tables.** The four tables above stay the core. Extensions are added only when a card in the run needs them:
  - `parties`: address, city, state, country, phone and email for customers and entities.
  - `kyc_attributes`: customer_id, attribute, value and effective_date, for income, employer type, business type, benefits enrollment and so on. A key–value table keeps new persona attributes from needing schema changes.
  - `relationships`: from_id, to_id, kind and percent. Kinds are beneficial_owner, controller, signatory, registered_agent, trustee and family.
  - `cash_detail`: txn_id, denomination, count.
  - `events`: see R46.
  - `watchlist`: see R47.

  Each card lists the tables and fields it needs (this extends R12). The run's data dictionary says which tables are present, so an institution can map them onto its own TMS feed.
- R43. **Transactions gain optional party detail columns.** These are counterparty address, counterparty bank (or BIC), originator name, originator address and location (city, state and country of the activity, for non-branch channels). Missing data is written as an empty CSV field, and the data dictionary defines empty as "not provided". Type 1B cards refer to that definition.
- R44. **Isolation still applies to every new table.** No red flag name, role or evidence tag may appear in any new column, attribute name, relationship kind, event type or ID. Attribute names and relationship kinds come from a fixed, neutral vocabulary in the world core, not from the model. The world core enforces this the same way it does for codes.

**World core generation**

- R45. **Background populations for peer-relative and shared-attribute red flags.** Each episode is embedded in background customers from the same segment and region. These are drawn from the normal model and the institution profile (R19).
  - Type 2B: peers give the deviation something to compare against. The detector computes peer statistics from the background, not from constants on the card.
  - Type 3A: background customers have realistic address and phone sharing (households, apartment buildings), so that only the planted sharing pattern is unusual.
  - This extends the background silence check in Plan 2026-11-09-001, Unit 4, to the new tables.

**Events and watchlists**

- R46. **Type 6: the triggering event is observable.** A TMS or investigator can only connect a transfer to an arrest or designation if it can see the event. Events go in an `events` table (entity_id, event_type, event_date, source) using a neutral vocabulary: `designation`, `arrest_reported`, `indictment`, `adverse_media`. This is the kind of feed institutions get from screening or negative-news vendors. The red flag is the timing of the transactions relative to the event. The event row itself is background context: it is not cited as evidence and is not in the answer key.
- R47. **Type 7: default to a synthetic watchlist.** A run that includes Type 7 cards exports a `watchlist` table of fictional sanctioned persons and entities in the format of the OFAC SDN list. Episodes link to it through names, aliases, shared addresses or relationships. Episodes never name real people as associates, family members or owners of synthetic wrongdoing.
- R48. **Real-list screening is opt-in and limited.** Optionally, the user can supply a real public sanctions list file, such as the OFAC SDN list, to test whether their screening catches direct name matches. Episodes may then include a counterparty whose name exactly matches a listed entity. They never invent relationships, family members or activity for real people.

**Type-aware routing and playbooks (added 2026-11-11)**

- R50. **Routing is internal.** Each red flag gets a set of taxonomy tags: a primary type plus any secondary types, each with a probability. They come from the typed decision interface (R21). Jev is the intended backend. It becomes the default only once it beats frontier-model structured output on the labelled routing set, especially on calibration (R21). The frontier model is always the fallback when the Jev key is missing or the service fails (revised 2026-11-12 after design review). Users never see types, tags, probabilities or the word "Jev". Routing only decides which questions they get and how scenarios are shown.
- R51. **When routing is unsure, add playbooks rather than ask.** Every tag above a lower threshold is included, so an uncertain red flag gets the questions for each plausible type. Extra questions cost less than missing ones, and the scenario check (R29–R30) catches a wrong route.
  - The one exception is exclusion. A red flag is only excluded as not observable (Type 8) when routing is confident.
  - An uncertain exclusion becomes a plain-language question to the user, e.g. "Could this show up in a customer's transactions or account details?", with the reason.
- R52. **Composable playbooks, not one agent per type.** There is one playbook per taxonomy subtype. Each holds:
  - guidance for the card author, example author and generator
  - the observable tables and fields it needs (R42)
  - its intake question template (R53)
  - default timeframe phases (R41)
  - its scenario display (R54)

  One agent harness loads the playbooks for all of a red flag's tags. When playbooks combine, questions are merged without duplicates, timeframe phases take the longest default, and the primary tag decides the main scenario display.
- R53. **Type-specific intake questions.** Questions are about customer behavior in plain language, never about types (this extends R18 and R20). Institution-profile questions are asked once, not per red flag (R19). Each playbook asks at least:

  | Type | Asks about |
  |---|---|
  | 1A / 1C / 1D | Amount band, time window, channels and instruments, denominations (1C) |
  | 1B | Which party details are missing, and on which kind of payment |
  | 2A / 2C | Who the customer is (occupation, income, required attributes), what's normal for them, how big the departure is |
  | 2B | Who counts as a peer, what's normal for peers, how far above peers |
  | 3A | What is shared (address, phone, agent), by how many people |
  | 3B | The flow's shape, number of accounts, number of hops, speed |
  | 3C | Entity kinds, ownership layers, where entities are formed |
  | 4A / 4B | Which jurisdictions count (default list, editable), or how far from home |
  | 5A / 5B | How long normal lasts, how big the change is, what does *not* change (5B) |
  | 6 | Which event, and how soon after it the activity happens |
  | 7 | How the episode links to the watchlist (name match, shared address, ownership) |

- R54. **Type-specific scenario display.** Approval scenarios (R29) are shown the way the red flag is best understood:
  - 1A/1B/1C/1D: a transaction table
  - 2A/2B/5A/5B: a before/after or customer-vs-peers chart
  - 3A: a "who shares what" table
  - 3B/3C: a money-flow or ownership diagram
  - 6: a timeline with the event marked
  - 7: the watchlist entry next to the matching party

  Mixed red flags show the primary display plus the others.
- R55. **Routing is audited and repeatable.** For each routing decision, the audit trail records the tags, probabilities, backend and playbook versions. A card records the playbook versions it was built with. When the user's answers change what the red flag means (e.g. they edit the meaning sentence), routing runs again. If the tags change, only the new playbook's questions are asked.
- R56. **Isolation is unchanged.** A playbook's detector guidance is general to the type, e.g. "compute peer statistics from the background population". It never includes example-author output or generator hints. Example authors and the generator still never see detector code.

**Normal behavior profiles (added 2026-11-11)**

> **R57–R59 are replaced (2026-12-05)** by R83–R92 in `docs/brainstorms/2026-12-02-customer-segments-requirements.md` (customer segments, with approval in the app). Kept here for history; implement the segments requirements instead.

- R57. **A library of normal behavior profiles, picked from who the customer is.** The engine chooses a customer's everyday activity from their type, segment and occupation or industry, instead of one retail default.
  - Individuals: salaried, hourly or gig worker, self-employed, retiree, student, benefits recipient.
  - Businesses: cash-intensive (restaurant, convenience store, car wash), retail store, professional services, construction and trades, import/export, money services business, nonprofit, shell or holding company (little organic activity).
  - Each profile sets the kinds of activity, how often they happen, typical amounts, the cash vs. card vs. transfer mix, seasonality and a size scale (a 3-person café vs. a 40-person restaurant).
  - Occupations and industries not in the library map to the nearest profile.
  - A business never falls back to individual behavior, or the reverse. A missing profile is an error, not a silent default.
- R58. **The user signs off on normal behavior for their institution.** Normal differs between institutions and segments, so profiles are part of the institution profile (this extends R19). In the app, each profile in use is shown in plain language:
  - a sentence, e.g. "A typical small restaurant deposits cash 3–4 times a week, about $800–$2,500 each time, and receives card settlements most days"
  - a sample month for one simulated customer
  - a few charts: amounts by channel, and activity over a year to show seasonality

  The user can accept a profile as is or adjust it with plain controls: how often, typical amounts, cash share, size, seasonality. They see a fresh sample after each change, then sign off. Questions are about customer behavior, never about alert thresholds (R20).
- R59. **The library's defaults work before sign-off.** A user can approve cards and run episodes on the default profiles. The run report says which profiles were used and whether each was signed off or a default, so results are never presented as calibrated when they aren't. Only profiles that a run actually uses (for red flag customers and the background population, R45) need attention.
- R60. **Red flags act on the signed-off profile.** Interventions replace or add to a customer's profile activity for a window, as today. A card's parameters may be relative to the profile (e.g. "cash deposits rise to 3–5× the customer's usual monthly cash", or "card revenue stays flat"). So the same approved card produces amounts that make sense for each institution and segment. A card's settings stay what the user approved; only the realized amounts follow the profile.
- R61. **Profile changes are versioned and re-checked.**
  - Each signed-off profile is versioned. Cards, runs and episodes record the profile versions they used.
  - Changing a profile re-runs the background silence check (Plan 2026-11-09-001, Unit 4) for every approved detector, on background customers drawn from the new profile.
  - A detector that now fires on normal customers marks its card `needs_attention`. The app explains this in plain language, e.g. "Your new normal for restaurants looks like this red flag. Review either the restaurant profile or the red flag."

**Scale**

- R49. **Long histories stay fast.** A single episode with 104 weeks of history, plus its background population, builds and runs through all detectors in seconds. The target is under 10 s per episode on a laptop; confirm it in planning. It must also stay deterministic, the same as the rest of the world core (R11).

## Success criteria

- For each taxonomy type 1–7, at least one card from the taxonomy's "suggested prototype" list passes Stage A, using only tables in the observable contract.
- Triage on the hand-labelled set (R17's 90% criterion) also assigns the correct taxonomy type at least 85% of the time.
- Routing on the hand-labelled set: the primary tag is correct at least 85% of the time, and the tag set misses a needed type on fewer than 5% of red flags. Jev and frontier-model output are both scored on the same set (R21) and the comparison is kept as a regression check.
- A user can review and adjust the profiles a run uses, and sign them off in under about 15 minutes, without seeing rule names or code.
- Episodes built from the same card under two different signed-off profiles both pass the card's detector, and their amounts follow each profile.
- A non-technical tester completes intake and approval for one red flag of each type without meeting taxonomy terms.
- A scan of every observable table, including the new ones, finds no red flag names, roles or tags.

## Scope boundaries

- No real-person grounding beyond exact matches against a user-supplied list (R48).
- No trade documents, invoices or KYC document images; those are R38.
- No live API calls to sanctions, PEP or corporate registries at run time. Lists are files, versioned with the run.

## Outstanding questions

- Resolved 2026-11-10: Type 6 events go in an observable `events` table (R46).
- Resolved 2026-11-10: synthetic watchlist by default, plus opt-in exact-match screening against a real list the user supplies (R47–R48).
- [Affects R42][Planning] **Optional tables vs. always exporting everything.** Exporting every table in every run is simpler. It may also make the absence of a table less of a hint about which red flags are present.
- [Affects R41][Needs research] Sensible defaults for the jurisdiction risk list. The FATF grey/black lists change; decide where the versioned list file comes from and how often it is refreshed.

## Key decisions

- **Composable playbooks over per-type agents** (2026-11-11). Many red flags span types (1A plus 3A, 5B plus 2A). Composition handles them without a tie-break, and keeps about one playbook per subtype instead of a full set of prompts per type.
- **Jev is internal** (2026-11-11). It decides which questions to ask; the user never sees it.
- **Sequencing** (2026-11-11). Plan 2026-11-09-001's triage outputs taxonomy tags with probabilities behind the R21 interface, using a frontier model for now. Jev, playbooks, and type-specific questions and displays come in a follow-up plan.

- **Normal behavior is the user's to sign off** (2026-11-11). It varies between institutions and segments, and red flags are defined against it. Defaults keep things moving before sign-off, and the report says when they were used.

## Next steps

1. `/ce:plan` a plan for this work after Plan 2026-11-09-001 lands. Order: the Jev backend and playbook framework (R50–R52, R55); normal behavior profiles with their sign-off (R57–R61); contract extensions and world core generators (R42–R45); playbooks with their questions and displays type by type, starting with 1A, 2A and 3A (R53–R54); then events and watchlist (R46–R48).
2. Have it build on Plan 2026-11-09-001's structured card parameters and triage, not change them while that plan is in progress.
