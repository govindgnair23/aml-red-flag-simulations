---
title: "feat: NAICS industry groups for business segments"
type: feat
status: completed
date: 2026-12-08
origin: docs/brainstorms/2026-12-02-customer-segments-requirements.md
---

# NAICS industry groups for business segments

**Goal:** Business segments choose their industries from the official NAICS 2022 four-digit industry groups instead of a hand-written list of 30 shop types, so segments such as family farms, car dealers or money transmitters can be expressed (R85, R87).

**Why:** The drafting agent refused a "Family farms" segment because farming was not in the fixed industry list. The list stays fixed and code-owned, because the industry word reaches the observable `occupation_or_industry` column (R93a), but it should cover the economy.

## Decisions

- **Source:** the U.S. Census Bureau's `2-6 digit_2022_Codes.xlsx` (census.gov/naics). Only the generated code-and-title list is committed, in `segments/naics.py`; the spreadsheet is not.
- **Level:** four-digit industry groups (308 in NAICS 2022). Excluded: sector 92 (Public Administration: government, not business customers), 4911 Postal Service (a single federal operator) and 8141 Private Households (households, not businesses). That leaves 298.
- **Observable value:** the NAICS title exactly as published (for example "Restaurants and Other Eating Places"). No new column; the CSV layout is unchanged.
- **Occupations** for individual segments are unchanged.
- **Legacy default background** (`stage_b/background.py`) keeps its own words, so runs without segments and Stage A's fixed background worlds stay byte-identical.
- **Built-in Small business** uses NAICS titles for its three industries (4441 Building Material and Supplies Dealers, 7225 Restaurants and Other Eating Places, 6212 Offices of Dentists). On start, a built-in whose only row is the untouched version-1 draft is refreshed to the current built-in; anything edited or approved is left alone.

## Units

- [x] **Unit 1: NAICS vocabulary.** `segments/naics.py` holds `NAICS_INDUSTRY_GROUPS` (code → title); `vocabulary.INDUSTRIES` is its titles. Tests: count, exclusions, farming present, old shop words refused, titles unique.
- [x] **Unit 2: Built-ins, prompts and fixtures.** Update the Small business built-in, prompt examples, UI placeholders and test fixtures to NAICS titles; refresh untouched built-in drafts on start (test).
- [x] **Unit 3: Leak guard and docs.** Confirm current card names don't collide with the larger vocabulary; update `docs/architecture.md`.
- [x] **Unit 4: Verify.** Full `uv run pytest` and `uv run ruff check .`; the Stage A four-table golden is unchanged.
