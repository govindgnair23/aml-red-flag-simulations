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
- R2. A person approves each card's meaning and behavior before the card is used, through the local app (R29–R30), never by editing YAML. This is the main point where human judgment enters, and it is reused across all runs.
- R3. Each card has a **detector**: code written by a frontier model in a sandbox. It defaults to DuckDB SQL over the exported tables, and uses Python with networkx for time-ordered graph patterns. It returns hits that carry evidence: customer IDs, account IDs, transaction IDs, time window and an explanation.
- R4. A detector is validated against examples built for its card: one positive example, plus one **near-miss** per condition that breaks that single condition (and, where unavoidable, the conditions defined on top of it; see `depends_on` in the architecture). A separate model call writes these examples and never sees the detector code. The detector must fire on the positive and on none of the near-misses.
- R5. A person signs off on a red flag in the local app, by approving its meaning and its behavior on example scenarios (R30). They are not required to read the detector code. Approval freezes the card and detector, recording versions and a detector hash.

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

- R24. *(Superseded by R27 on 2026-11-09: the primary surface is now a local web app, not a chat interface. The adapter principle below still holds.)* The product is a chat interface over the agent backend. The flow is: intake → Stage A review → run → results. Questions (R18), triage results (R17), card and detector review (R5) and run results are rendered from structured data. The core does not depend on any UI protocol. AG-UI (agent↔front-end event streaming with human-in-the-loop interrupts) and/or A2UI (UI components described declaratively by the agent) are adapters on top.

**Non-technical users and the local app (added 2026-11-09)**

- R27. **Users are non-technical.** The primary surface is a **local web app**: a long-lived process on the user's machine serving pages on 127.0.0.1 over a headless API. Every input and every confirmation goes through it, with clear prompts and guidance. That covers pasting red flags or uploading an advisory, triage overrides, questions, approvals, starting runs and downloading results. Chat (CopilotKit) and an MCP adapter are optional later clients of the same API (R37).
- R28. **Cards are drafted by AI** from the pasted text or uploaded advisory (card author plus triage, R16–R17). The user never edits YAML.
- R29. **Card parameters are structured.**
  - Every threshold is a named, typed parameter: value, unit, comparison and semantics, e.g. `window: 5, unit: calendar_days`. Parameters replace the free-text `rule` strings.
  - The card shows as a plain-language sentence with the parameters as editable fields, each with a short "why".
  - Variation dimensions link to the parameter they vary.
  - Any edit or clarification made after examples exist bumps the card version and reruns Stage A.
- R30. **Approval is by meaning and behavior.**
  - **Meaning:** the user confirms the sentence and its parameters.
  - **Behavior:** the user sees at most about 5–8 scenarios. Each has a one-line story and only the relevant transactions, with the deciding ones highlighted, plus the verdict (Flagged / Not flagged). The user answers Agree / Disagree / Not sure.
  - **Edge questions:** these come only from boundaries the card parameters don't settle (e.g. 5 calendar days vs 5×24 hours). Answers become permanent examples and parameter clarifications.
  - **"Not sure"** blocks approval of that boundary until the user either answers it or chooses to narrow the variation range to exclude it. Either choice is recorded.
  - **Approve:** a single action in the app. It writes an audit record: card version, detector hash, answers, sweep results, who and when.
  - **Technical details:** the detector SQL stays available under "technical details" but is never required reading. An **evidence pack** (card, detector, hash, sweep results, answers) can be exported for an institution's model-risk review.
- R31. **Variant sweep with an oracle derived from the card.** The positive example is a parameterized intervention. Stage A replays it (same named draws) with one variation setting at a time, plus a few pairwise combinations, swept across and around each parameter's threshold.
  - Each variant's **expected verdict is computed from the approved card parameters**: e.g. `n_deposits = 2` against `min_count = 3` gives *silent*. It never comes from detectors agreeing with each other.
  - Three independent parties must agree: the card parameters (approved by a person), the realized intervention settings (example author), and the detector verdict (detector author). A mismatch between any two is a failure, attributed to whichever party is wrong where possible.
  - A second, independently written detector is **not** part of v1. Agreement between detectors that read the same card isn't evidence of correctness. It may be added later to look for disagreements on dimensions the sweep doesn't cover.
- R32. **Checks that SQL review used to cover:**
  - every detector stays silent on several ordinary background worlds (different seeds and segments), not just one;
  - hits must not over-cite: `txn_ids` include only the transactions that make the red flag true. For example, a funnel hit cites the out-of-area deposits and the outflows that move them, not rent and card spend in the same window.
- R33. **An OS-level sandbox is a prerequisite.** User-supplied text and documents reach authors whose code runs on the user's machine. Before the app accepts pasted or uploaded input, model-written code must run under OS-level isolation (no network, writes only to its workspace, reads limited to what it needs), not only the in-process import guard.
- R34. **The local app is locked down.**
  - It binds to 127.0.0.1 only, uses a per-session token, and checks the Origin/Host headers, so no other web page and no tool-using assistant can submit actions.
  - Approval exists only as a human action in the app.
  - A server-side state machine enforces the order: draft → meaning approved → Stage A passed → approved. A run refuses cards that aren't approved.
- R35. **Keys and cost.**
  - Model API keys are entered in the app and stored in the OS keychain, never in a `.env` file, a page or an API response.
  - Before a job starts, the app shows the expected time and an approximate model cost.
- R36. **Install.** CLI launch only for v1 (changed 2026-11-10, user decision): the app starts with one command, `uv run redflag-sim app`, after a one-time `uv sync`; it asks for the model API key on first use. A double-click launcher, app bundle or installer is out of scope for v1.
- R37. **MCP adapter (optional, later).**
  - It's a thin client of the local app's API. It has no approve tool, and every confirmation links back to the app.
  - The host assistant never authors cards, examples or detectors; the app runs its own authors.
  - We don't claim the answer key is hidden from hosts that have file access (Claude Code, Codex). Answer keys are written to a separate directory. A host must never be used as the system under test in the same workspace.
  - Institution profile answers sent through an MCP host also reach that host's model provider. The adapter must say so.

**Approval refinements (added 2026-11-14, from the first live approvals)**

These came from approving the structuring and funnel cards in the app. On the funnel card, "debits" counted the customer's rent and card spending, so the detector cited about 20 unrelated transactions and fired at 79%, against an 80% threshold. On the structuring card, answering an edge question silently sent the card back to the check and discarded 7 scenario answers. The numbers R62–R66 continue after the type coverage requirements (R40–R61).

- R62. **Every aggregate condition has a confirmed scope.**
  - Any condition that sums, counts or compares transactions states which transactions count: kinds and channels, direction, and whether transfers between the customer's own accounts are included.
  - The card author proposes the scope, and the user confirms it on the Meaning page as a plain checklist, e.g. "Which money leaving the account counts as moving on? wires, cash withdrawals, ATM, person-to-person; not card purchases, not bills and rent".
  - Meaning cannot be confirmed while a scope is unanswered.
  - The detector author, the card's own check (oracle and measures) and the example author all use the same confirmed scope.
- R63. **Thresholds are firm or approximate.**
  - Each threshold parameter is marked **firm** (exact, e.g. the $10,000 currency transaction report amount) or **approximate**, with a margin (e.g. "about 80%, give or take 5 points").
  - The card author proposes which, with a reason. The user confirms in plain words: "Is 80% a firm line, or roughly 80%?" and, if roughly, "How close is close enough?", with a suggested default.
  - There is no blanket default margin; regulatory amounts default to firm.
- R64. **Inside a margin, either result is acceptable.**
  - In Stage A, a detector result inside an approximate threshold's margin is not a mistake. Boundary variants for approximate thresholds sit just outside the margin on each side. Firm thresholds keep exact boundary variants, so `<` vs `<=` and calendar vs. rolling mistakes are still caught.
  - In Stage B, labelled episodes never use variation settings inside a margin, because their ground truth would be ambiguous.
  - The card and the answer key record the margins used.
- R65. **Answers that change meaning come first, and are flagged; agreed scenarios carry over.**
  - Edge questions (which can change the card) are shown before scenarios (which can't).
  - Before an answer that changes the card is applied, the app says so: "This answer changes what the red flag means, so the check will run again."
  - After a re-check, "agree" answers carry over for scenarios whose settings and expected result are unchanged. Only new or changed scenarios need an answer.
- R66. **Durations are shown in days; hours only below a day.** Everywhere a person reads a duration (the Meaning page, the meaning sentence, scenarios, edge questions, check results):
  - A duration of 24 hours or more is written in days, e.g. "7 days", not "168 hours". A remainder is added only when it's needed: "5 days and 15 hours".
  - Hours appear only for durations under a day, e.g. "18 hours".
  - The rolling vs. calendar choice is explained in plain words, not as a unit:
    - calendar: "counted by calendar date (Monday to Sunday is 7 days)"
    - rolling: "counted from the exact time (Monday 5 pm to the next Monday 5 pm)"
  - Stored values and semantics don't change; only what's displayed.

**Recorded scope, not yet designed (added 2026-11-09)**

- R38. **Documents and artifacts.** Where a red flag involves documents (e.g. faulty invoices, faulty identification), episodes include them. They're produced by an image-generation model or a separate document agent called by the main agent. This needs a `/ce:brainstorm` pass: observable format, how detectors or reviewers verify a document "contains" the red flag, and label leakage through file metadata.
- R39. **Training use.** The output may also be used to train AML systems, not only to evaluate them. This needs a `/ce:brainstorm` pass on what changes: scale, diversity, whether recall-only episodes need negatives for training, and dataset licensing and provenance.

## Success Criteria

- For 2 real red flags, Stage A produces detectors that pass all positive and near-miss examples, and a reviewer can approve each card and detector in under 15 minutes.
- A run of 10 episodes across 4 red flags produces only accepted episodes. Every answer-key label is backed by a detector hit on tagged evidence, and no unintended hits occur.
- An institution can load the three CSVs into its TMS without seeing any labels, and get per-flag recall back from the scorer.
- Given a FinCEN advisory's full red flag list, triage matches a hand-labelled set of about 50 red flags on at least 90% of them. Every exclusion has a reason the user can read.
- A non-technical user goes from pasting a red flag to an approved card without reading YAML or SQL. They answer at most about 8 scenarios and edge questions per red flag, in under 15 minutes of their own time.
- For both prototype cards, the variant sweep runs at least 20 card-derived variants per card. At least one deliberately planted detector mistake per card (e.g. `<` vs `<=`, calendar vs 24-hour window) is caught by the sweep and not by the single-condition near-misses.
- The coverage plan for 10 episodes across 4 red flags meets its constraints (each flag at least k times, at least 2 multi-flag episodes) whenever that is possible, and says which constraint it relaxed when it isn't.

## Scope Boundaries

- No false-positive measurement for the TMS. Recall is the goal, and there is no large background population of unrelated customers.
- Not adversarial: there is no loop in which the generator adapts to the institution's TMS.
- Tuning to a specific institution's customer behavior is a later phase. For now, profiles and history use generic, reasonable defaults.
- No graph database. Graphs are built in memory from the tables when a detector needs one.
- No multi-agent LangGraph pipeline and no tool-catalog search. Agents get a small set of filesystem and code-execution tools.
- Red flags that aren't observable are excluded, not approximated. No case-notes or free-text channel is synthesized for now.
- Single user, on a local machine. No hosted or multi-user deployment, and no shared accounts.
- No second independent detector in v1 (R31).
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
- **A local web app is the primary surface; MCP is an optional thin client (2026-11-09, after design review)**: Stage A takes minutes, and the review must still be there when the user comes back, so a long-lived local process is needed anyway. Every confirmation already happens on pages. Installing a Python MCP server into Claude/Codex is the hardest step for a non-technical user. MCP clients differ in their elicitation and MCP Apps support. Institution profile answers sent through an MCP host would also go to the host's model provider.
- **The expected verdict comes from the card, not from detectors agreeing (2026-11-09)**: two detectors that read the same card make correlated mistakes. Deriving each variant's verdict from the approved card parameters gives a verdict source independent of either author.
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
- [Affects R24, R27][Technical] Front-end stack for the local app: server-rendered pages (no Node toolchain, easier to package) vs a React/CopilotKit front end. Plan default: server-rendered first; CopilotKit only if chat or generative UI is wanted.
- [Affects R33][Resolved 2026-11-09] macOS only for now, using a Seatbelt `sandbox-exec` profile behind a pluggable sandbox runner. Linux and Windows are out of scope.
- [Affects R35][Technical] The cost estimate: a price table per model plus token counts measured from earlier runs.
- [Affects R38, R39][User decision] Brainstorm documents/artifacts and training use before Stage B fixes its output format.

## Next Steps

- Plan 001 (in progress): `docs/plans/2026-09-30-001-feat-world-core-and-detector-prototype-plan.md`. The world core and Stage A detector prototype; its card schema supports profile parameter references (R19), and its world core implements the normal model, interventions and named draws (R25–R26).
- Plan `2026-11-09-001` (written): guided card approval in a local app. Structured parameters, AI card author plus triage (headless API), variant sweep with the card-derived oracle, background and over-citation checks, OS sandbox, workflow state machine and audit, the local web app, keychain and cost estimates, CLI launch only (R27–R36).
- Plan `2026-11-09-002` (next, can run in parallel): thin Stage B. Single-flag episodes, answer key, recall scoring, no allocator. It gives the approval flow something to feed.
- Later: full Stage B (multi-flag episodes, coverage allocator R22–R23, investigator scoring), the institution profile (R19), the typed decision interface and Jev evaluation (R21), the optional MCP adapter (R37), and documents/artifacts and training use (R38–R39, after a brainstorm).
