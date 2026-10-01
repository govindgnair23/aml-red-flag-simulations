---
date: 2026-09-30
topic: episode-synthesis-redesign
---

# Red flag episode synthesis (redesign)

## Problem Frame

Financial institutions need to know whether their transaction monitoring system (TMS) actually detects the red flags regulators call out, for example the red flags listed in a FinCEN alert or advisory. Separately, teams building AI investigators need labeled cases to measure whether the investigator can name the red flags present in a set of transactions.

Both need the same thing: synthetic **episodes**, i.e. sets of customers, accounts and transactions that verifiably contain a known set of red flags. The downstream system (TMS or AI investigator) sees only the transactions and related customer/account data. The ground truth comes from the red flags the generating agent was asked to produce, and a detector confirms that they are actually present.

The original design (Specifier → Seeder → Simulator → Verifier, with a catalog of ported AMLSim/AMLgentex tools) put most of its effort into closed-loop tuning of distributions. It had no notion of episodes, labels, account history or balances, and its pattern tools leaked typology names into the data. Frontier models can now write both the pattern logic and the detection logic directly, so the system is redesigned around that. The old design is archived in `docs/archive/`.

## Requirements

**Red flag definitions (Stage A: once per red flag)**

- R1. Each red flag is captured as a versioned **red flag card**. A card holds:
  - the source wording and citation
  - a short list of explicit **conditions** with concrete thresholds
  - the customer/account/transaction fields it needs in order to be observable
  - **variation dimensions** with ranges, i.e. the ways the red flag can legitimately appear
- R2. A person approves each card's conditions before the card is used. This is the main point where human judgment enters, and it is reused across all runs.
- R3. Each card has a **detector**: code written by a frontier model in a sandbox. It defaults to DuckDB SQL over the exported tables, and uses Python with networkx for time-ordered graph patterns. It returns hits that carry evidence: customer IDs, account IDs, transaction IDs, time window and an explanation.
- R4. A detector is validated against examples built for its card: one positive example, plus one **near-miss** per condition that breaks that single condition. A separate model call writes these examples and never sees the detector code. The detector must fire on the positive and on none of the near-misses.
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

**Outputs and scoring**

- R12. Observable output is CSV: `customers.csv`, `accounts.csv`, `transactions.csv`. It contains no labels and no typology names.
- R13. The answer key is kept separate. It records, per episode: red flag IDs, evidence transaction IDs, account IDs, variation settings, and card/detector versions.
- R14. TMS scoring: map the institution's alerts (customer/account plus date) to episodes. Report recall per red flag and per variation dimension.
- R15. AI investigator scoring: the investigator receives an episode plus the candidate list of red flags and returns the flags it finds, with evidence. Report precision, recall and F1 per episode, plus evidence overlap. Recall is the headline number, but precision is reported so that claiming every flag doesn't win.

## Success Criteria

- For 2 real red flags, Stage A produces detectors that pass all positive and near-miss examples, and a reviewer can approve each card and detector in under 15 minutes.
- A run of 10 episodes across 4 red flags produces only accepted episodes. Every answer-key label is backed by a detector hit on tagged evidence, and no unintended hits occur.
- An institution can load the three CSVs into its TMS without seeing any labels, and get per-flag recall back from the scorer.

## Scope Boundaries

- No false-positive measurement for the TMS. Recall is the goal, and there is no large background population of unrelated customers.
- Not adversarial: there is no loop in which the generator adapts to the institution's TMS.
- Tuning to a specific institution's customer behavior is a later phase. For now, profiles and history use generic, reasonable defaults.
- No graph database. Graphs are built in memory from the tables when a detector needs one.
- No multi-agent LangGraph pipeline and no tool-catalog search. Agents get a small set of filesystem and code-execution tools.

## Key Decisions

- **Frontier models write the detectors and the pattern logic**: models are reliable at writing code once the pattern is specified. The remaining risk is interpreting the red flag, which approved conditions plus near-miss tests guard against.
- **The generator and the detector are kept apart**: the detector is written from the card alone and frozen before any generation. The generator sees only pass/fail and which condition failed, never the detector code. This prevents the two from converging on the same wrong reading of the red flag.
- **Tables are the main data form; graphs are built from them**: most red flags are about time windows and totals, which SQL/pandas handle well. Network red flags need time-ordered paths, which are easier in Python than in graph query languages. SQL detectors are also easier for compliance reviewers to read.
- **A deterministic world core instead of a pattern library**: the model writes pattern logic per episode, and the core enforces the invariants that make episodes realistic and leak-free.
- **An episode is a script plus a seed**: this gives stronger reproducibility than replaying LLM tool calls.

## Dependencies / Assumptions

- The red flags come from public regulator material (FinCEN alerts and advisories, FATF, FFIEC).
- Institutions can run CSV-format transactions through their TMS, or map from the CSV layout to their own.
- A frontier Claude model is available through `langchain-anthropic`.

## Outstanding Questions

### Deferred to Planning

- [Affects R3][Technical] How should the sandbox run code: a local subprocess with a timeout and limited imports, or a Deep Agents sandbox backend?
- [Affects R12][Technical] Which exact CSV columns and transaction code list? Start generic (ISO 20022-inspired codes) and allow a mapping per institution later.
- [Affects R4][Needs research] Can near-misses be produced by mutating a positive mechanically, or do they need a model call per condition?
- [Affects R6][User decision, non-blocking] Which FinCEN alert supplies the first set of real red flags? The prototype defaults to cash structuring and funnel accounts (FIN-2014-A005).

## Next Steps

→ `/ce:plan` is done for the first slice: `docs/plans/2026-09-30-001-feat-world-core-and-detector-prototype-plan.md`.
