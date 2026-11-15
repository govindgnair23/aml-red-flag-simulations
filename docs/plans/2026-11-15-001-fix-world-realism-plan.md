---
title: "fix: World realism (ATM daily limit, mechanical timestamps)"
type: fix
status: completed
date: 2026-11-15
origin: docs/plans/2026-11-11-001-feat-stage-b-episode-generator-plan.md
---

# fix: World realism

## Overview

The first live Stage B episode (2026-11-15, structuring + funnel, accepted on attempt 1) passed every check but had two tells that a reviewer or AI investigator could use:

1. **ATM volume.** The funnel's outflow ran through 70 ATM withdrawals of $480–$600, up to $3,280 a day on one account. Real ATM limits are about $500–$1,000 a day. Neither the world core nor the feasibility probe knows about channel limits.
2. **Mechanical timestamps.** The seven funnel deposits were at 09:13, 09:14, … 09:19 on different days, and the structuring deposits' minutes ran 17, 19, 18, 20, 21. The script computed the minute from a loop index. "Realistic timestamps" was only enforced as teller hours.

## Decisions

- *Superseded by plan 2026-11-15-002 (institution profile): the limit is now the default profile's ATM daily limit, and branch hours are its teller hours; `ATM_DAILY_LIMIT` and `BRANCH_OPEN_HOUR`/`BRANCH_CLOSE_HOUR` are gone.*
- **ATM daily limit is a world invariant.** `ATM_DAILY_LIMIT = $1,000` per account per calendar day, checked in `World.build()`, raising `WorldInvariantError`. It applies to every script (Stage A examples and Stage B episodes) and to the normal model. A slot whose settings can't be built within the limit fails the feasibility probe and is resampled or relaxed, as any infeasible vector is.
- **Mechanical timestamps are a Stage B episode problem, not a world invariant.** It is a heuristic, so it reports generator-facing problems from `run_episode` (fixed wording, no detector information) rather than refusing to build. `world.realism.mechanical_times(postings)` checks a flag's tagged postings, grouped by code, when there are at least 4:
  - every posting has the same time of day;
  - every posting has the same minute past the hour (e.g. all on the hour);
  - the minutes past the hour are distinct and consecutive (13, 14, 15, 16);
  - the time of day changes by the same step from one posting to the next.
  Chance false positives for drawn times are about 1 in 10,000 at n = 4 and fall fast with n.
- **Prompts say both.** `world_api.md` lists the ATM limit with the invariants. The generator prompt says to draw times with `ctx.time_on` or a named draw, never from a loop index.

## Units

- [x] Unit 1: `ATM_DAILY_LIMIT` invariant in `world/core.py`, tests in `tests/world/test_world_invariants.py`.
- [x] Unit 2: `world/realism.py` with `mechanical_times`, tests in `tests/world/test_realism.py`.
- [x] Unit 3: `stage_b.episode.check_flag` reports mechanical times; fixtures draw their times; tests in `tests/stage_b/test_episode.py`.
- [x] Unit 4: prompts (`world_api.md`, `generator.md`) and `docs/architecture.md`.

## Follow-ups (not in this plan)

- The approved funnel card's positive posts its outflow as one posting, so with the limit an ATM outflow is now always infeasible for it and the probe relaxes that channel. Regenerating the positive to split ATM outflows across days needs a Stage A rerun (live model calls, user approval).
- Stage A's example checks could apply `mechanical_times` too.
