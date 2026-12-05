---
date: 2026-12-02
topic: customer-segments
extends: 2026-11-10-red-flag-type-coverage-requirements.md
replaces: R57–R59 (the fixed profile library and its sign-off), see "Relation to earlier requirements"
---

# Customer segments and normal behaviour (project A)

## Problem frame

Every customer today gets one of two hard-coded behaviours (`DEFAULT_RETAIL_RULES`, `DEFAULT_SMALL_BUSINESS_RULES`), unless a script hand-tunes it. Real institutions differ: a community bank's customers look nothing like a global bank's, and a test only means something if the red flags sit inside the kind of customers the institution actually monitors.

The user wants to choose **which customers are being tested** (a segment such as retail salaried, small cash-intensive businesses or money service businesses), agree what **normal** looks like for them, and then plant red flags among them.

This is project A of two. It also lays the ground for project B, which tests the AI investigator under realistic information conditions (below). Project B needs every customer to have a **true profile**: the facts that explain their activity.

## Why

- **Realism per institution.** Normal activity shapes how many false alerts a monitoring system raises and how hard a case is to investigate. It has to match the institution's own customers.
- **Ground truth for investigations.** The user's view: with perfect information about a customer, every case can be decided correctly. False positives come from what the institution doesn't know; false negatives come from what the customer misrepresented. Both start from a true profile, which project A creates.
- **The monitoring system's view doesn't change.** It relies mostly on numeric attributes, so it keeps seeing the same four tables; it just sees more realistic normal activity.

## Goals

- The app suggests customer segments that fit the institution, and the user picks one or more.
- For each segment, the agent drafts normal behaviour; the user reviews it in plain language, adjusts it, or answers more questions; the user approves it.
- Every generated customer has a true profile of exact facts, and their normal activity follows from it.
- A run draws its episode customers and background customers from the chosen segments.
- Normal activity is cheap (no model calls per customer), reproducible from a seed and reviewable before anything is planted in it.

## Non-goals

- Anything about what the investigator sees (KYC documents, disclosure levels, case notes, provider records, misrepresentation, confidence scoring). That is project B.
- KYC columns in the observable tables. The monitoring system's data stays the four core tables.
- Per-customer narratives written by a model. Deferred to project B, which needs prose for documents.
- Segments whose activity the data can't hold yet (correspondent banking with nested accounts, for example). They are listed as "coming later", not approximated.
- Peer-relative red flags (type 2B) and shared-attribute red flags (type 3A). Segments make them possible later; they aren't delivered here.

## Anti-goals

- **Normal activity that gives away the answer.** If an ordinary customer never does something that a red flag does, the mere presence of that activity identifies the red flag.
- A segment the user approved quietly drifting: generated activity that doesn't match the approved settings.
- Red flag names, roles or tags reaching any observable column, ID or customer attribute through segment or profile data.
- Model-written code generating normal activity.

## Requirements

**Institution and segment suggestions**

- **R83. Institution kind and lines of business.** The Institution page gains the institution's kind (community bank or credit union, regional bank, large or global bank) and its main lines of business (retail, small business, commercial, private banking, money services, correspondent, ...). They are versioned and audited with the institution's settings, but kept outside the generation profile (R67–R82), so changing them never changes generated activity. *(Amended 2026-12-02 during planning: each draft records the revision it was drafted from.)*
- **R84. Suggested segments.** From R83, the agent suggests a short list of customer segments (about 3–8) in plain language, each with one sentence on who they are. The user may pick suggested segments or describe their own; a described segment goes through the same drafting (R86).
- **R85. Only segments the data can hold.** A segment is offered only if the template vocabulary (R87) can express its normal activity. Anything else is shown as "coming later" with the reason, never approximated.

**Drafting and approving normal**

- **R86. Agent drafts, user reviews, "ask me more".** For a chosen segment, the agent drafts a segment template (R87) from the institution profile and the segment. It never sees cards, their thresholds or detectors; the kinds of activity the red flags need (R92) reach it only as a list of activity kinds computed by code, such as "foreign wires" or "cash deposits". The user sees:
  - a plain summary ("Small restaurants: monthly revenue $40,000–$120,000, about 35% of gross receipts in cash, ..."),
  - a sample month and a year view (for seasonality) for one generated customer, and
  - simple controls to adjust each setting.

  "Ask me more" switches to a question-by-question session in which the agent asks what it is unsure about and updates the draft from the answers. The user approves the template; only approved templates can be used in a run.
- **R87. Structured templates from a fixed vocabulary.** A segment template is a set of named settings from a fixed vocabulary owned by the world core, for example: customer type; revenue or income range; share of income in cash; number and kind of regular counterparties (suppliers, employer, landlord); payroll size; card spending; ATM use; checks; wires and ACH; foreign activity share and countries; seasonality; account age. Settings are ranges or choices, never code, and each has a defined unit and denominator (cash share *of gross receipts by value*). Revenue, payroll and supplier costs are drawn together so that a business stays solvent. The agent can only fill in settings the vocabulary has; anything else is reported as not expressible (R85).
- **R88. Versioned and frozen.** Approved templates are versioned like cards. A change creates a new version; a run pins the versions it used. The run report names each template version used.
- **R89. Templates honour the institution profile.** Generated activity never breaks the institution's offered types or limits (R67–R82); a template setting that can't be met is refused when drafting, with the reason.

**Customers and true profiles**

- **R90. True profiles drawn by code.** Each customer in a run is drawn from a segment template by code, from the run's seed: a true profile of exact facts (for example: business type, years trading, monthly revenue, cash share, number of employees, regular suppliers, foreign suppliers and their countries). No model calls. Same seed, same customers.
- **R91. Activity follows the true profile, verified on the rows.** The world core generates each customer's normal activity from their true profile, through the existing rules machinery (`world/rules.py`). The preview, background customers and episode customers all use this one trusted path. What was promised is checked on the generated rows (after any postings the institution profile drops), so a customer whose profile has a 35% cash share has about that share in cash. Stable customer facts and month-to-month variation use separate named draws.
- **R91a. Episode customers come from the same path.** For an episode, the pipeline draws the customer's true profile and hands it to the generator. The episode script creates that customer through a world-core call that applies the profile's rules; the script can't change them, and the episode check verifies that activity outside the red flag window matches the profile. The generator sees that customer's true profile (it holds no detector information), never detectors or other customers' profiles.
- **R92. Red flags only widen normal, and only at approval.** When drafting a segment, the user names the red flags they plan to test in it (red flag statements are enough; they need not be approved cards yet). Code turns them into the kinds of activity they need (a channel, a code, foreign counterparties), and the template includes each of those in ordinary activity at a level realistic for the segment, even if rare. A segment with no foreign red flag planned may have no foreign activity; with one, some ordinary customers have ordinary foreign activity too. Red flags never narrow normal.
- **R92a. A run never changes normal.** Ordinary activity depends only on the approved template versions, the institution profile and the seed, never on which red flags a run picks. With the seed and segments fixed, adding or removing a compatible red flag leaves every ordinary customer's rows byte-identical (a required test). When a run chooses a red flag that needs activity a chosen segment lacks, the app offers to add it ("Small restaurants don't send foreign wires. Add rare ordinary foreign supplier wires to their normal?"). Yes drafts a new template version with that activity at a realistic level; the user reviews and approves it (with its detector checks, R96) before the run starts, and the run uses the new version. No leaves that red flag out of that segment.
- **R93. True profiles in the answer key.** The answer key holds every customer's true profile (episode and background customers alike), keyed by customer ID with the template version, so project B can build on it. The observable tables don't gain any profile fields.
- **R93a. The existing observable customer fields are declared values, not the truth.** `occupation_or_industry` and `expected_monthly_volume` are already in `customers.csv`. In project A they hold what the customer would plausibly declare at onboarding: the occupation or industry, and expected volume as a rounded band derived from the true profile, never its exact figure. Project B takes them over as part of the bank's profile.

**Runs**

- **R94. Runs pick segments.** The run form gains a segment choice (one or more approved templates). Episode customers and background customers are both drawn from the chosen segments, so a red flag sits among its peers. The allocator spreads each red flag over the chosen segments it fits (customer type, the activity kinds it needs); linked customers in one episode come from the same segment. A red flag that fits none of the chosen segments is refused at start with the reason.
- **R94a. Built-in starting segments.** Today's two behaviours become two ready-made templates ("Retail salaried", "Small business"). They are shown for review and need one approval like any other template, so a user can run without drafting anything. Stage A's examples and its fixed background worlds keep using them unchanged.
- **R95. Red flags act on the profile.** An episode's red flag activity is added to, or replaces part of, the customer's profile activity for its window, as interventions do today. Cards whose parameters are relative to normal ("three times usual monthly cash", R60) are not part of project A; they stay in the coverage plan (Unit 6), which defines "usual" from rows the monitoring system can see.

**Checks and changes**

- **R96. Normal is checked against approved red flags.** When a template is approved or changed, every approved card's detector runs over a population of generated customers from it, alone and mixed with the other approved segments. Each card's positive examples are also replayed with that segment's ordinary activity around them, to catch a detector that cites ordinary rows alongside planted ones. A detector that fires on ordinary customers is reported in plain words with the example ("Ordinary small restaurants trigger the structuring rule"), and the user chooses: adjust the template, or send the card back for review. Until that's resolved, runs combining that template and that card are refused. Resampling until the detector is silent is not allowed. When a card is approved later, the same check runs against every approved template. Results are recorded per card version, template version, institution profile version and generation rules version; earlier checked combinations stay usable.
- **R96a. Institution changes reach templates.** When the institution profile changes, each approved template is re-checked against it (R89). A template whose settings can no longer be met is flagged for review and can't be used in runs until it's updated.
- **R97. Reproducible.** A run's customers and normal activity are fully determined by its seed, the pinned template versions and the institution profile version.

## Relation to earlier requirements

- **R57–R59** (a fixed library of about 13 profiles, chosen from the customer's type and occupation, signed off on one page) are replaced by R83–R92: segments are chosen by the user and drafted per institution, and the library becomes the template vocabulary.
- **R60** (red flags act on the profile, relative parameters) carries over as R95.
- **R61** (versioning and re-checks) carries over as R88 and R96.
- **R45** (background from the same segment) is delivered by R94.

## Project B, recorded so A doesn't block it

Project B tests the AI investigator under realistic information conditions. Agreed so far (not requirements yet):

- Each customer has a **true profile** (project A) and a **bank's profile**: what the institution knows from onboarding.
- Episodes get an **information condition**:
  1. full picture: the KYC profile explains everything;
  2. missing: the explaining fact is nowhere the investigator can see, so it should say what's missing and lower its confidence;
  3. scattered: the fact is recoverable from other sources (earlier case notes, an outside data provider's records, clues in the transactions);
  4. misrepresented: the declared profile is false.
- The investigator gets the bank's profile at a disclosure level: complete, partial or incomplete.
- The investigator's answer includes a recommendation, a confidence, the missing information it names, and the facts it used with their sources. Scoring covers calibration, reconstruction and misrepresentation detection, against both the truth and what was knowable.
- The monitoring system is not affected.

## Approaches considered

1. **Structured templates; code draws customers and activity** (chosen). Fast, reproducible, reviewable as a summary and a sample month; true profiles are exact facts that project B can turn into documents. Limited to the vocabulary: new kinds of behaviour need code.
2. **The agent writes a generator script per segment.** Most flexible, but slow and paid per segment, hard for a non-technical user to review, and able to drift from what was approved.
3. **Structured numbers plus model-written life stories per customer.** Richer, but a model call per customer; the stories mostly serve project B's documents, so they move there.

## Decisions made in conversation

- Segments are chosen by the user, suggested from the institution's kind and lines of business.
- The agent drafts normal; the user reviews; "ask me more" for a question-by-question session.
- Red flags only widen normal, and the widening is fixed when the segment is approved, from the red flags the user plans to test in it (R92, R92a). A run never changes normal. A red flag added later that needs new activity prompts a new, approved segment version rather than a refusal or a silent run-time change (the user chose this middle path on 2026-12-05 over per-run widening, accepting that it costs a re-approval when interests change).
- Approach 1: structured templates.
- The monitoring system's tables don't change; profiles mainly serve investigations (project B).
- Two projects, A before B.

## Calls made while writing (check these)

- About 3–8 suggested segments.
- Users can describe a segment of their own, not just pick suggested ones.
- True profiles of background customers go in the answer key too.
- A run may combine several segments; the allocator spreads red flags over the segments they fit (R94).
- R96: a detector that fires on ordinary customers leaves the card approved, but runs combining that card and template are refused until the user resolves it.
- R86: the drafting agent never sees cards; it gets only a code-computed list of activity kinds.
- R91a: the generator sees the episode customer's true profile.
- R93a: `occupation_or_industry` and a rounded `expected_monthly_volume` band stay observable as declared values.
- R94a: today's two behaviours become ready-made templates that need one approval.
- R95: relative parameters stay out of project A.
- R96a: an institution change flags templates that can no longer be met.

## Review notes

- **Advisor (GPT Astra 6.2, 2026-12-02):** warned that choosing a run's red flags must not change how ordinary customers are generated, or the background reveals the targets; asked for a byte-identical test. Also: check detectors against every segment and replay positives inside ordinary activity (R96), verify promised shares on generated rows and keep businesses solvent (R87, R91), keep relative baselines on observable rows (R95, deferred), and don't publish the exact true volume (R93a).
- **Builder check:** asked how episode customers get their profiles (R91a), how widening relates to frozen templates (R92), how detector hits on ordinary customers interact with runs (R96), whether defaults stay usable (R94a), how multi-segment runs allocate (R94), whether relative parameters are in scope (R95), what the observable customer fields hold (R93a), what the drafting agent sees (R86) and what institution changes do (R96a).

## Left to the builder

- The exact template vocabulary and its first set of settings.
- How a template maps onto `world/rules.py` rules and draws.
- The page layout for the review and "ask me more".
- How many generated customers R96's check uses.
