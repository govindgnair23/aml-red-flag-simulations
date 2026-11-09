---
date: 2026-09-30
topic: episode-synthesis-redesign
---

# Red flag episode synthesis (redesign)

## Problem Frame

Financial institutions need to know whether their transaction monitoring system (TMS) actually detects the red flags regulators call out, for example the red flags listed in a FinCEN alert or advisory. Separately, teams building AI investigators need labeled cases to measure whether the investigator can name the red flags present in a set of transactions.

Both need the same thing: synthetic **episodes**, i.e. sets of customers, accounts and transactions that verifiably contain a known set of red flags. The downstream system (TMS or AI investigator) sees only the transactions and related customer/account data. The ground truth comes from the red flags the generating agent was asked to produce, and a detector confirms that they are actually present.

The original design (Specifier → Seeder → Simulator → Verifier, with a catalog of ported AMLSim/AMLgentex tools) put most of its effort into closed-loop tuning of distributions. It had no notion of episodes, labels, account history or balances, and its pattern tools leaked typology names into the data. Frontier models can now write both the pattern logic and the detection logic directly, so the system is redesigned around that. The old design is archived in `docs/archive/`.

The intended product is a chat interface with the agent behind it. The user pastes in a set of red flags. The agent screens out the ones that can't be expressed in transaction data, and asks the user for whatever the red flags leave unspecified, such as what a customer's normal activity looks like. It then produces episodes, some of which combine several red flags.

## Requirements

**Red flag definitions (Stage A: once per red flag)**

- R1. Each red flag is captured as a versioned **red flag card**. A card holds:
  - the source wording and citation
  - a short list of explicit **conditions** with concrete thresholds
  - the customer/account/transaction fields it needs in order to be observable
  - **variation dimensions** with ranges, i.e. the ways the red flag can legitimately appear
- R2. A person approves each card's conditions before the card is used. This is the main point where human judgment enters, and it is reused across all runs.
- R3. Each card has a **detector**: code written by a frontier model in a sandbox. It defaults to DuckDB SQL over the exported tables, and uses Python with networkx for time-ordered graph patterns. It returns hits that carry evidence: customer IDs, account IDs, transaction IDs, time window and an explanation.
- R4. A detector is validated against examples built for its card: one positive example, plus one **near-miss** per condition that breaks that single condition (and, where unavoidable, the conditions defined on top of it; see `depends_on` in the architecture). A separate model call writes these examples and never sees the detector code. The detector must fire on the positive and on none of the near-misses.
- R5. A person signs off on a detector (code plus the pass/fail table across examples). Approved cards and detectors are then frozen and versioned.

**Episode generation (Stage B: per run)**

- R6. Input: a set of approved cards (for example 4 targeted red flags out of a list of about 10 candidates) and a number of episodes (for example 10). Output: that many varied episodes. Each episode involves multiple customers/accounts and contains 1–3 of the targeted red flags.
- R7. A generator agent writes one script per episode against a deterministic **world core**. The script creates:
  - customers with KYC profiles
  - accounts with open dates and opening balances
  - **prior history** consistent with each profile, before the episode window
  - the episode's red-flag activity
- R8. The world core enforces invariants that generated code cannot break:
  - running balances (no unintended overdraft)
  - money arrives before it leaves
  - valid transaction codes
  - amounts rounded to cents
  - realistic timestamps
  - IDs that reveal nothing
  - the CSV layout
  - evidence tags that never appear in the observable output
- R9. Every approved detector (targeted and distractor) runs on every episode. An episode is accepted only if:
  - every intended detector fires, using the transactions the generator tagged as evidence
  - no unintended detector fires, including on prior history

  Failures go back to the generator with specific reasons, for a bounded number of repair attempts.
- R10. Episodes are spread across each card's variation dimensions so results can show which forms of a red flag a TMS misses, not just a single pass/fail.
- R11. Each episode is reproducible from its saved script plus its seed.
- R25. **Normal model plus interventions.**
  - The world core models each customer's normal behavior as a set of rules (e.g. salary twice a month, rent, card spend, occasional cash). Running these rules produces history.
  - A red flag is an **intervention**: for chosen customers and a time window, it replaces or adds rules. It may also add parties, such as out-of-area depositors for a funnel account. Everything else keeps running normally, so balances and history stay consistent.
  - Combining red flags means applying several interventions. Two interventions that change the same rule incompatibly are reported as a conflict before generation.
- R26. **Named draws.** Every random choice in the world core is identified by a name (e.g. `cust/2026-02/rent_amount`). Its value comes from the seed plus that name, not from its position in a sequence. As a result, rerunning a world with a different intervention leaves every draw outside the intervention identical. This makes a **counterfactual replay** possible: same randomness, one change.

**Outputs and scoring**

- R12. Observable output is CSV: `customers.csv`, `accounts.csv`, `transactions.csv`. It contains no labels and no typology names.
- R13. The answer key is kept separate. It records, per episode: red flag IDs, evidence transaction IDs, account IDs, variation settings, and card/detector versions.
- R14. TMS scoring: map the institution's alerts (customer/account plus date) to episodes. Report recall per red flag and per variation dimension.
- R15. AI investigator scoring: the investigator receives an episode plus the candidate list of red flags and returns the flags it finds, with evidence. Report precision, recall and F1 per episode, plus evidence overlap. Recall is the headline number, but precision is reported so that claiming every flag doesn't win.

**Intake (chat, in front of Stage A)**

- R16. The user supplies a set of red flags in a chat (pasted text or a document such as a FinCEN alert). The agent turns them into draft cards (R1).
- R17. **Triage.** Each red flag is classified as one of:
  - **visible in transactions**
  - **visible with profile/account fields** (e.g. occupation, account age, counterparty jurisdiction)
  - **not observable** (e.g. in-person behavior at a branch, refusal to provide ID, adverse media)

  A red flag counts as simulatable only if every field its card needs is an exported column (R12). Red flags that aren't observable are excluded, with a reason. The user can override any classification. The run report lists excluded red flags so the institution knows they were not tested.
- R18. **Missing details are collected from the user as structured questions.** Each question records: the parameter, its type, a suggested default, the allowed range, why it's needed, and whether it belongs to the card or the institution profile. The core produces these questions as data, and any UI renders them.
- R19. **Institution profile.** Facts about what normal looks like at the institution are asked for once and reused across all cards and runs. Examples: monthly cash deposits for retail customers have a mean of $2,000 and a standard deviation of $800; typical balances, product mix and geography. Card conditions may refer to profile parameters (e.g. "monthly cash > baseline mean + k·sd"). The history generator (R7) reads the profile.
- R20. **Questions ask about customer behavior, never about the institution's alert thresholds.** Cards define what the red flag means. Variation dimensions (R10) deliberately spread episodes on both sides of where a reasonable threshold would sit, so the episodes test the TMS instead of reflecting its own rules back.
- R21. **Typed decision points.** Triage (R17), the pair compatibility check (R22) and chat flow decisions (e.g. "is parameter X now resolved?") go through one typed interface. A question with its allowed answers (choice, score or yes/no) goes in; an answer with a probability comes out. Answers below a confidence threshold are sent to the user. The backend can be swapped: a frontier model's structured output by default, with TypeSafe Jev as a candidate (see Outstanding Questions).

**Coverage planning (start of Stage B)**

- R22. **Compatibility.** For the targeted red flags, the agent proposes which pairs and triples tell a coherent story when they share actors and a time window, e.g. structuring into an account, funnelling to one account, then a wire to a high-risk jurisdiction. Each proposal comes with a rationale and a probability (R21). Groupings in the source advisory count as supporting evidence.
- R23. **Coverage plan.** A deterministic optimizer assigns red flags, combinations and variation settings to the N episodes so that:
  - each targeted red flag appears at least k times
  - each card's key variation dimensions are covered
  - each compatible pair appears together at least once, where N allows

  It prefers pairs with higher compatibility scores. The generator then writes each episode against its assigned slot. Detectors (R9) remain the final check on whether the combination worked.

**Product surface**

- R24. The product is a chat interface over the agent backend. The flow is: intake → Stage A review → run → results. Questions (R18), triage results (R17), card and detector review (R5) and run results are rendered from structured data. The core does not depend on any UI protocol. AG-UI (agent↔front-end event streaming with human-in-the-loop interrupts) and/or A2UI (UI components described declaratively by the agent) are adapters on top.

## Success Criteria

- For 2 real red flags, Stage A produces detectors that pass all positive and near-miss examples, and a reviewer can approve each card and detector in under 15 minutes.
- A run of 10 episodes across 4 red flags produces only accepted episodes. Every answer-key label is backed by a detector hit on tagged evidence, and no unintended hits occur.
- An institution can load the three CSVs into its TMS without seeing any labels, and get per-flag recall back from the scorer.
- Given a FinCEN advisory's full red flag list, triage matches a hand-labelled set of about 50 red flags on at least 90% of them. Every exclusion has a reason the user can read.
- The coverage plan for 10 episodes across 4 red flags meets its constraints (each flag at least k times, at least 2 multi-flag episodes) whenever that is possible, and says which constraint it relaxed when it isn't.

## Scope Boundaries

- No false-positive measurement for the TMS. Recall is the goal, and there is no large background population of unrelated customers.
- Not adversarial: there is no loop in which the generator adapts to the institution's TMS.
- Tuning to a specific institution's customer behavior is a later phase. For now, profiles and history use generic, reasonable defaults.
- No graph database. Graphs are built in memory from the tables when a detector needs one.
- No multi-agent LangGraph pipeline and no tool-catalog search. Agents get a small set of filesystem and code-execution tools.
- Red flags that aren't observable are excluded, not approximated. No case-notes or free-text channel is synthesized for now.
- The first build slice (Plan 001) has no chat UI. Intake, profile and coverage planning come in later plans. Plan 001 only makes sure the card schema can refer to profile parameters.
- Jev is not adopted yet; it is evaluated against a labelled set first (R21).

## Key Decisions

- **Frontier models write the detectors and the pattern logic**: models are reliable at writing code once the pattern is specified. The remaining risk is interpreting the red flag, which approved conditions plus near-miss tests guard against.
- **The generator and the detector are kept apart**: the detector is written from the card alone and frozen before any generation. The generator sees only pass/fail and which condition failed, never the detector code. This prevents the two from converging on the same wrong reading of the red flag.
- **Tables are the main data form; graphs are built from them**: most red flags are about time windows and totals, which SQL/pandas handle well. Network red flags need time-ordered paths, which are easier in Python than in graph query languages. SQL detectors are also easier for compliance reviewers to read.
- **A deterministic world core instead of a pattern library**: the model writes pattern logic per episode, and the core enforces the invariants that make episodes realistic and leak-free.
- **An episode is a script plus a seed**: this gives stronger reproducibility than replaying LLM tool calls.
- **What a red flag means and what normal looks like are kept apart**: card conditions are about what the red flag means, so they're reusable across institutions. The institution profile describes what normal looks like at one institution. Keeping them separate lets cards be shared and makes the profile a lightweight first step toward the later calibration phase.
- **The LLM proposes combinations, an optimizer allocates them, detectors verify them**: LLMs judge well which red flags fit together but tend to cluster on the obvious choices. A deterministic allocator guarantees coverage.
- **Decision points are typed and their backend is swappable**: calibrated probabilities make "ask the user only when unsure" work. Keeping the interface typed lets us compare backends (frontier model vs Jev) without changing the logic around them.
- **Normal model plus interventions, with named draws (a lightweight structural-causal-model framing)**: normal behavior is a set of rules, a red flag is an intervention on them, and a near-miss is the same intervention with one setting changed, replayed with the same randomness. Named draws guarantee that a near-miss differs from its positive only in the targeted condition, which an LLM-written near-miss cannot guarantee. No causal-inference library and no learning causal graphs from data. Plan 001 keeps the normal model simple. A richer, profile-driven rule chain (segment → occupation → expected volumes → transactions) comes with the institution profile in Plan 003. The two halves of the chat intake map onto this: "what is normal" sets up the normal model, and "what the red flag means" defines the intervention.
- **The UI protocol is an adapter, not a dependency**: AG-UI and A2UI are still evolving. The core produces structured questions and results, and the chosen protocol renders them.

## Dependencies / Assumptions

- The red flags come from public regulator material (FinCEN alerts and advisories, FATF, FFIEC).
- Institutions can run CSV-format transactions through their TMS, or map from the CSV layout to their own.
- A frontier model is available through a LangChain provider package, with its key in the provider's usual environment variable. The default is an OpenAI model via `langchain-openai` (`OPENAI_API_KEY`).

## Outstanding Questions

### Deferred to Planning

- [Affects R3][Technical] How should the sandbox run code: a local subprocess with a timeout and limited imports, or a Deep Agents sandbox backend?
- [Affects R12][Technical] Which exact CSV columns and transaction code list? Start generic (ISO 20022-inspired codes) and allow a mapping per institution later.
- [Affects R4, R26][Needs research] Can most near-misses be produced by counterfactual replay (the positive's intervention with one setting changed), with the separate LLM example author kept only as a fallback? Plan 001 uses the LLM author. Replay is a follow-up once named draws are proven.
- [Affects R6][User decision, non-blocking] Which FinCEN alert supplies the first set of real red flags? The prototype defaults to cash structuring and funnel accounts (FIN-2014-A005).
- [Affects R21][Needs research] Evaluate TypeSafe Jev (typed decisions with calibrated probabilities; early access since 2026-09-15) against frontier-model structured output on the hand-labelled triage set. Compare accuracy and calibration (is a 0.7 probability right about 70% of the time?). Adopt it only if it clearly wins on calibration; at this volume, speed and cost don't decide it.
- [Affects R19, R25][Technical] Profile structure, including how profile parameters feed the normal-model rules: which segments (retail, small business, MSB, ...) and which statistics (amount and frequency distributions per transaction code, balance ranges)? Keep it small, and grow it only as cards need parameters.
- [Affects R23][Technical] Allocator algorithm: greedy pairwise covering is probably enough. Decide k and how to relax constraints when N is small.
- [Affects R24][Technical] AG-UI vs A2UI vs both, and the front-end stack. Deferred until the intake flow works in a CLI.

## Next Steps

- Plan 001 (in progress): `docs/plans/2026-09-30-001-feat-world-core-and-detector-prototype-plan.md`. The world core and Stage A detector prototype; its card schema supports profile parameter references (R19), and its world core implements the normal model, interventions and named draws (R25–R26).
- Plan 002 (`/ce:plan`): Stage B. Episode generator, coverage planning (R22–R23), answer key, scoring.
- Plan 003 (`/ce:plan`): intake. Triage, structured questions, institution profile, typed decision interface (R16–R21), run first through a CLI.
- Plan 004 (`/ce:plan`): chat UI adapter (R24).
