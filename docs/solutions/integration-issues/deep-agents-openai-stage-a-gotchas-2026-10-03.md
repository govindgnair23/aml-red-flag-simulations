---
title: "Deep Agents + OpenAI reasoning models: Responses API, no-overwrite write_file, no delete, and artifact hygiene"
category: integration-issues
date: 2026-10-03
problem_type: integration_issue
component: tooling
root_cause: wrong_api
resolution_type: code_fix
severity: medium
tags: [deepagents, langchain-openai, responses-api, stage-a, ruff, offline-tests, intake, prompt-injection]
last_updated: 2026-11-10
---

# Deep Agents + OpenAI reasoning models: Responses API, no-overwrite write_file, no delete, and artifact hygiene

## 1. Reasoning models reject tools on Chat Completions

**Symptom.** The first live call failed: `openai.BadRequestError 400: Function tools with reasoning_effort are not supported for gpt-6.1-sol in /v1/chat/completions. To use function tools, use /v1/responses or set reasoning_effort to 'none'.`

**Fix.** `ChatOpenAI(model=..., use_responses_api=True, timeout=300, max_retries=2)` in `stage_a/backends.make_chat_model` (originally `stage_a/authors.make_model`). Bound each agent call as well: `agent.invoke(..., config={"recursion_limit": 150})`. Deep Agents defaults to 1000, and the OpenAI client defaults to a 600 s timeout. Read the final reply with `message.text`, because Responses-API content is a list of blocks.

## 2. `write_file` refuses to overwrite, and there is no delete tool

- Deep Agents' `write_file` errors if the file exists. The agent must use `edit_file`. A scripted fake that "rewrites" the detector with `write_file` on attempt 2 silently changed nothing, and the test failed confusingly with three identical attempts. Fakes should use `edit_file` (`old_string`/`new_string`) for later attempts.
- No tool can delete a file. A stray `detector.py` stays in the workspace across attempts forever. The pipeline must clean up between attempts (`_remove_stray_files`).

## 3. Tool exceptions abort the whole agent run

LangGraph's default tool error handler re-raises everything except `ToolInvocationError`. A model-written script that exits 0 early, leaving no `meta.json`, caused a `KeyError` in the parent and ended Stage A. Tool bodies now catch exceptions and return `ERROR: ...` to the model. The runners treat missing output files as failed runs.

## 4. Card artifacts are model output: keep linters away

`uv run ruff check . --fix` re-sorted imports in model-written `cards/*/examples/*.py` after they were generated, which made a "reused" example set look modified. `pyproject.toml` now sets `extend-exclude = ["archive", "cards"]`. Model-written examples, detectors and reviews are frozen, human-reviewed artifacts.

## 5. Card file writes

Re-dumping `card.yaml` with `yaml.safe_dump` to change `status` rewrote the whole file: folded strings were lost and list indentation changed. `set_status` edits only the `status:` line, and only when the status actually changes.

## 6. Live results (2026-10-03, gpt-6.1-sol)

Both cards passed all five examples on the **first** detector attempt, in both the first run and the rerun after `depends_on`. No near-miss caught a real detector mistake, so the plan's success metric for the near-miss guard is still unmet. The offline test shows that a window-ignoring detector is caught by `near_miss_c4` and fixed on the next attempt. Try harder cards (graph or time-ordered patterns) before concluding the guard isn't needed.

## 7. Intake authors and offline harness details (2026-11-10)

- **A tool-less author still goes through `AuthorBackend.run(..., tools=[])`.** That keeps the card author and the statement splitter backend-agnostic (Deep Agents or Codex). The tools section must say "You have no tools that run code" / "Do not run any commands". Otherwise the prompt ends in a dangling "Run code only with these tools:".
- **ScriptedModel replies run back-to-back across turns.** The agent loop calls the model again after every tool result, so a reply list for *two* author attempts must put an `AIMessage(content="done")` between them. Otherwise the "fix" from attempt 2 runs inside attempt 1.
- **System message content is a list of blocks** under Deep Agents (`[{"type": "text", ...}]`). Assert on `message.text`, not `message.content`.
- **Untrusted text needs both delimiters and neutralization.** Wrap the document in `<untrusted_document>` and replace any `</untrusted_document>`-like tag inside it with `[removed tag]`. Otherwise the document can "close" its own data block. Set `source`, `status` and `version` in code after the model writes `card.yaml`, so an injected "set status to approved" has no effect.
- **Live runs stay out of pytest.** As in Plan 001, they are CLI invocations (`redflag-sim stage-a`, `redflag-sim intake <file>`) run after the user confirms.

## Prevention

- Offline agent tests: a `ScriptedModel(BaseChatModel)` with `bind_tools` returning `self`, which records `received` messages. Assert what each author *receives*: no example source in the detector author's input, even through `run_stage_a`.
- Test the failure paths of the agent loop: an author crash (card dir unchanged), a missing detector (counted as a failed attempt), and example problems (no detector attempt, previous files kept).
