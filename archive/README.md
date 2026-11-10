# Archived code

`legacy/` holds the code and tests from the superseded four-agent design: the tool catalog, discovery/registry, the AMLSim/AMLgentex pattern ports, scheduling, monitoring, the workflow skeleton and empty agent stubs. It was moved here on 2026-10-03 when the episode-synthesis redesign began (see [docs/archive/README.md](../docs/archive/README.md) for the matching design docs).

- **Reference only.** It isn't imported, tested (`pytest` collects only `tests/`) or linted (`ruff` excludes `archive/`).
- **It won't run as is.** It imports `src.tools.*` paths that no longer exist, and `patterns.py` needs the untracked `references/` checkout of AMLSim/AMLgentex.
- Don't build new code on it. If an idea from here is worth keeping, reimplement it under `src/redflag_sim/` with tests.
