# ce-review: feat/plan-001-world-core vs redesign/episode-synthesis (2026-10-03)

Reviewers: correctness, testing, maintainability, security, reliability, kieran-python.
Skipped: learnings-researcher (no docs/solutions yet), agent-native (no UI surface).

## Applied (commits f5a5882..7f58733)
- P1 normal model crashed when starting mid-month on the account open date (open check deferred until after range filter)
- P1 non-atomic card updates in Stage A (install at end; crash leaves card untouched; missing detector = failed attempt; attempts >= 1)
- P1 replace= suppression untested (mutation-checked test added)
- P2 #4 Python detectors could read host files -> Stage A accepts detector.sql only (user decision)
- P2 tool exceptions aborted agent runs; author calls unbounded; --work-dir rmtree unguarded
- P2 tests: fired-without-evidence, diff values, example retry/problem paths, status-independent fixtures, isolation through pipeline
- P2 example naming duplicated
- P3 weekend payroll (roll to Monday; rent moved to 3rd-5th), unmatched branch_states, CardError leaks, derive_tool_seed removed,
  Param/Source exported, dump_card_text, ctx.fake, Direction typing, .env in repo .gitignore, evidence column flag_id -> tag (user decision),
  SandboxResult.root, killpg race, mixed tz windows, world/hit/example-set guard tests, perf bound loosened to 5 s, world_api.md gaps

## Residual (not fixed, advisory)
- Move model/agent plumbing (make_model, _invoke) to a shared module before Stage B
- Outcome strings -> enum; core<->interventions lazy-import cycle -> world/errors.py
- Export leak check only knows evidence tags; pass card ids/names as extra needles in Stage B
- Same-timestamp postings apply in key order; no OS-level sandbox (needed before .py detectors or untrusted inputs)
- No test pins deepagents FilesystemBackend(virtual_mode) traversal blocking
