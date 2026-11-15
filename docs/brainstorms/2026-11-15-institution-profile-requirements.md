---
date: 2026-11-15
topic: institution-profile
extends: 2026-09-30-episode-synthesis-redesign-requirements.md
---

# Institution profile

## Problem frame

The first live Stage B episode (2026-11-15) took up to $3,280 a day out of one account through ATMs. No real institution allows that. Plan 2026-11-15-001 hard-coded an ATM daily limit of $1,000, but limits differ between institutions and between individual and business customers. Some institutions also don't offer some transaction types (wires at a small credit union, for example).

The generated data must stay **believable for this institution**. Above all, it must never contain a transaction the institution's systems would refuse. The profile is a guardrail on generated data only. Cards never read it, and a red flag's meaning never depends on it.

## Goals

- One institution-wide profile, set up front in the local app, that every world build obeys.
- No episode, example or background activity contains a transaction the profile forbids.
- Changing the profile never changes a card's meaning or reopens an approved card.

## Non-goals

- Soft norms ("wires are usually under $50,000"). Only hard limits, which the institution's systems enforce.
- Institution-specific transaction types or codes (Zelle, same-day ACH). The 15 standard types stay the vocabulary; the observable `code` column stays standard. A missing type is a code change to the world, not a profile entry.
- Per-run or per-episode overrides of the profile.
- Cards whose thresholds reference profile values ("just under the wire limit").

## Anti-goals

- A limit that a model-written script can skip, change or forget. That would make the limit meaningless.
- Profile values reaching a detector author, or a detector depending on them.

## Requirements

**Profile content**

- **R67. Offered transaction types.** The profile lists the 15 standard transaction types (`world.codes`), each offered or not. All are offered by default.
- **R68. Hard limits per customer type.** For each offered type and each customer type (`individual`, `business`), the profile holds an optional **daily limit** (sum per account per calendar day) and an optional **per-transaction limit**. Blank means no cap. Limits apply per account.
- **R69. Defaults.**

  | Type | Individual per day | Business per day | Per transaction |
  |---|---|---|---|
  | `ATM_WITHDRAWAL` | $1,000 | $1,000 | none |
  | `CARD_PURCHASE` | $5,000 | $10,000 | none |
  | `P2P_OUT` | $2,500 | $10,000 | none |
  | every other type | none | none | none |

  These replace the hard-coded `ATM_DAILY_LIMIT` (plan 2026-11-15-001). Teller cash is never capped; large amounts are reported, not refused.
- **R70. Teller hours.** The profile holds the teller-cash days and hours (default Mon–Sat 08:00–18:00), replacing `BRANCH_OPEN_HOUR`/`BRANCH_CLOSE_HOUR`.

**Enforcement (approach A)**

- **R71. The runner supplies the profile.** The app saves the profile as `institution.yaml` in its workspace. Whenever model-written code builds a world (Stage A examples, the variant sweep, Stage B episodes, feasibility probes), the sandbox runner copies the current profile into the sandbox, and `World()` loads it without the script passing anything. A script cannot choose a different profile.
- **R72. The world enforces it.** At `post` time and at `build()`, a posting of a type that isn't offered, a posting over a per-transaction limit, a day over a daily limit (per account, by the owner's customer type) or teller cash outside teller hours raises `WorldInvariantError`. The message names the limit and how to stay within it (more days, another offered channel).
- **R73. The parent re-checks.** The world is model-run code, so as with measured settings the verdict must not rest on the script's word: after every sandboxed build, the parent re-checks the exported CSVs against the profile, and a breach fails the build with the same message.
- **R74. Background activity obeys it.** Normal-model rules post only offered types and never breach a limit, deterministically (same seed and profile, same postings).
- **R75. Outside the app.** A `World` built with no profile supplied (tests, developer scripts) uses the default profile (R69, R70), so current behaviour is unchanged.

**Who sees it**

- **R76.** The example authors, the episode generator and the feasibility probe see the profile: the prompts list the offered types, the limits per customer type and the teller hours. Detector authors never see it, and it is not part of a card.
- **R77.** The observable CSVs don't contain the profile. Each build records the profile's version and hash with its answer files, and a Stage B run records the profile version it used. An episode is reproduced by its script, seed and profile version.

**Versioning and change**

- **R78. Versioned.** Each saved change gives the profile a new version, recorded in the app's audit log with the old and new values.
- **R79. Changing it doesn't reopen cards.** Approved cards stay approved. The feasibility probe rebuilds positives under the current profile, so settings that no longer fit are resampled or relaxed as today.
- **R80. Cards that need a type that's switched off.** When every type a card's condition can count is switched off (from its scope or measure codes), the app marks the card "can't run at this institution" with the reason, and Stage B leaves it out of runs. When only some are off, the card stays usable and the generator avoids the off types.

**App**

- **R81. First step.** An Institution page comes first in the app. It shows the profile filled in with defaults: an "offered" switch per type, a limits table (types × customer types, daily and per transaction) and teller hours. Until the profile has been confirmed once ("Use these settings"), Home shows it as step 1, and checks and runs are blocked with a link to it.
- **R82. Plain language.** Types appear with plain names ("ATM withdrawal", "Person-to-person transfer out"), amounts in dollars, limits as "$1,000 a day per account". Saving shows which approved cards (R80) a change affects before it is saved.

## Approaches considered

- **A. The sandbox runner supplies the profile (chosen).** The world loads it inside the sandbox and the parent re-checks the export. It is the only option where a limit really can't be broken, and it matches how the pipeline already sets seeds.
- **B. The script passes it in** (`World(seed, institution=...)`). Simpler world code, but a model-written script could forget it, edit it or build without it.
- **C. Check after export only.** Touches the least code, but background activity would still produce impossible transactions that get blamed on the generator, and Stage A would need the validator wired in separately.

## Decisions made in conversation

- Hard limits only; the purpose is believable data, especially no transaction the institution would refuse.
- Limits per customer type (individual, business).
- Offered/not-offered switches on the standard types; institution-specific types dropped.
- One institution-wide profile, no per-run overrides.
- Approach A.

## Calls made while writing (check these)

- The default values in R69 beyond the $1,000 ATM limit.
- Limits are per account, not per customer.
- R73's parent re-check, on top of in-world enforcement.
- R80's rule for when a card can't run ("every type a condition can count is off").
- R81 blocks checks and runs until the profile is confirmed once; defaults are one click.
- Stage A variants that can't be built under the profile (a card's variation range runs past a limit) are skipped and listed in `review.md`, not counted as failures; the Meaning page warns when a range crosses a limit.
- Internal transfer types can be switched off like any other; `World.transfer` then raises the usual not-offered error.

## Left to the builder

- The YAML shape of `institution.yaml` and how the runner places it (file next to the driver, read by `World()`).
- How normal-model rules stay within limits (skip, cap or split postings), as long as it is deterministic.
- Where the profile's version and hash sit in the answer files and the run record.
- Page layout within R81–R82.
