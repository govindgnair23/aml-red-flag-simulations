# Red flag simulations

Synthesizes labeled episodes of transactions that verifiably contain known AML red flags. Use them to measure whether a transaction monitoring system detects those red flags, or whether an AI investigator can identify them.

- Architecture: [docs/architecture.md](docs/architecture.md)
- Requirements: [docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md](docs/brainstorms/2026-09-30-episode-synthesis-redesign-requirements.md)
- Active plan: [docs/plans/2026-09-30-001-feat-world-core-and-detector-prototype-plan.md](docs/plans/2026-09-30-001-feat-world-core-and-detector-prototype-plan.md)
- Contributor and agent guidelines: [AGENTS.md](AGENTS.md)

```bash
uv sync
uv run pytest
```
