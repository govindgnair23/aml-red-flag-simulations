"""Author backends: how a Stage A author (an LLM agent) is run in its workspace.

- ``deepagents`` (default): a LangChain Deep Agent with a virtual-mode filesystem
  rooted at the workspace and the tools as LangChain tools. The model is any LangChain
  chat model, named ``provider:model`` (``openai:gpt-6.1-sol``,
  ``anthropic:<model>``, ``google_genai:<model>``, ``ollama:<model>``, ...) and built
  with ``init_chat_model``. Provider packages other than OpenAI and Anthropic are
  optional extras.
- ``codex`` (opt-in): ``codex exec -m <model>`` with the workspace as its root, for
  OpenAI models through a local Codex CLI login. Tools are shell commands
  (``python -m redflag_sim.stage_a.tools ...``). A Codex permission profile denies
  reads under ``$HOME`` except the workspace, the package source, the venv and the
  base Python, and turns the network off. That gives OS-level isolation the Deep
  Agents path does not have.

Both read the model from ``REDFLAG_SIM_MODEL``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool

import redflag_sim
from redflag_sim.stage_a.tools import check_detector_report, run_example_report

BACKEND_ENV = "REDFLAG_SIM_BACKEND"
DEFAULT_BACKEND = "deepagents"
BACKENDS = ("deepagents", "codex")
MODEL_ENV = "REDFLAG_SIM_MODEL"
#: ``provider:model`` as understood by LangChain's ``init_chat_model``.
DEFAULT_MODEL = "openai:gpt-6.1-sol"
#: Triage routing is a short classification, so it runs on a lighter model of its own.
ROUTER_MODEL_ENV = "REDFLAG_SIM_ROUTER_MODEL"
DEFAULT_ROUTER_MODEL = "openai:gpt-6-luna"
#: Never passed to Codex: it authenticates with the user's ChatGPT login.
#: Tools that build worlds from model-written scripts and so need the institution profile.
BUILD_TOOLS = frozenset({"run_example", "run_episode"})
#: Removed from the Codex subprocess environment (Codex uses its own login).
SECRET_ENV = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "JEV_API_KEY")

#: Deep Agents bounds: agent steps, and seconds and retries per model request.
AGENT_RECURSION_LIMIT = 150
MODEL_TIMEOUT_S = 300
MODEL_MAX_RETRIES = 2
#: Wall-clock bound on one ``codex exec`` call.
CODEX_TIMEOUT_S = 1800
CODEX_PROFILE = "redflag_author"

TOOL_DESCRIPTIONS = {
    "run_example": "run_example(name): run examples/<name>.py (e.g. name=\"positive\") and report errors or its declared outcome",
    "check_detector": "check_detector(): run detector.sql on a sample of ordinary bank activity",
    "run_episode": (
        "run_episode(): build episode.py in the sandbox and check it against slot.json and the cards "
        "(world invariants, flag tags, settings, the card's conditions, history, arrangement and timing)"
    ),
}
TOOL_COMMANDS = {"run_example": "run-example <name>", "check_detector": "check-detector", "run_episode": "run-episode"}
#: The module whose CLI runs each tool (Codex runs tools as shell commands).
TOOL_MODULES = {
    "run_example": "redflag_sim.stage_a.tools",
    "check_detector": "redflag_sim.stage_a.tools",
    "run_episode": "redflag_sim.stage_b.tools",
}


class BackendError(RuntimeError):
    """The backend could not run (missing CLI, missing key, the agent process failed)."""


class AuthorBackend(Protocol):
    label: str

    def run(self, *, system_prompt: str, message: str, workspace: Path, tools: Sequence[str]) -> str:
        """Run one author session in ``workspace``; return its final reply."""
        ...


def model_spec() -> str:
    """The configured model as ``provider:model``; a bare model name means OpenAI."""
    spec = os.environ.get(MODEL_ENV) or DEFAULT_MODEL
    return spec if ":" in spec else f"openai:{spec}"


def router_model_spec() -> str:
    """The model for triage routing (``REDFLAG_SIM_ROUTER_MODEL``), as ``provider:model``."""
    spec = os.environ.get(ROUTER_MODEL_ENV) or DEFAULT_ROUTER_MODEL
    return spec if ":" in spec else f"openai:{spec}"


def split_model_spec(spec: str) -> tuple[str, str]:
    provider, sep, name = spec.partition(":")
    return (provider, name) if sep else ("openai", spec)


# ----------------------------------------------------------------------------- codex
def _toml_key(text: str) -> str:
    return json.dumps(text)  # a JSON string is a valid TOML basic string for these paths


@dataclass
class CodexBackend:
    model: str
    codex_bin: str = "codex"
    timeout_s: float = CODEX_TIMEOUT_S

    @property
    def label(self) -> str:
        return f"codex:{self.model}"

    def readable_roots(self) -> list[Path]:
        """What the author's shell may read under $HOME: package source, venv, base Python."""
        source = Path(redflag_sim.__file__).resolve().parents[1]
        return [source, Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve()]

    def config_args(self, workspace: Path) -> list[str]:
        filesystem = {str(Path.home().resolve()): "deny"}
        filesystem.update({str(p): "read" for p in self.readable_roots()})
        filesystem[str(workspace.resolve())] = "write"
        table = "{" + ", ".join(f"{_toml_key(k)} = {_toml_key(v)}" for k, v in filesystem.items()) + "}"
        settings = [
            f'default_permissions="{CODEX_PROFILE}"',
            f'permissions.{CODEX_PROFILE}.extends=":workspace"',
            f"permissions.{CODEX_PROFILE}.filesystem={table}",
            f"permissions.{CODEX_PROFILE}.network.enabled=false",
            'approval_policy="never"',
        ]
        return [arg for setting in settings for arg in ("-c", setting)]

    def tools_section(self, tools: Sequence[str]) -> str:
        lines = [
            "## Your workspace and tools",
            "",
            (
                "Your working directory is your workspace. Create and edit files there directly. "
                "You cannot read anything outside it except installed packages, and you have no network."
            ),
        ]
        if tools:
            lines += ["Run code only with these commands, from the workspace root:", ""]
            lines += [
                f"- `{sys.executable} -m {TOOL_MODULES[t]} {TOOL_COMMANDS[t]}`: {TOOL_DESCRIPTIONS[t]}"
                for t in tools
            ]
        else:
            lines.append("Do not run any commands.")
        return "\n".join(lines)

    def run(self, *, system_prompt: str, message: str, workspace: Path, tools: Sequence[str]) -> str:
        workspace = workspace.resolve()
        reply = workspace.parent / f".{workspace.name}.codex_reply.txt"
        reply.unlink(missing_ok=True)
        prompt = f"{system_prompt}\n\n{self.tools_section(tools)}\n\n# Task\n\n{message}\n"
        cmd = [
            self.codex_bin, "exec", "-m", self.model, "-C", str(workspace),
            "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--color", "never",
            "-o", str(reply), *self.config_args(workspace), "-",
        ]
        from redflag_sim.institution_runtime import INSTITUTION_ENV, active_profile

        env = {k: v for k, v in os.environ.items() if k not in SECRET_ENV and k != INSTITUTION_ENV}
        if set(tools) & BUILD_TOOLS:
            # Codex's sandbox can't read the app home, so the build tools get a copy of the active
            # institution profile in the workspace. Their results are advisory: the pipeline
            # re-runs every example and episode in this process under the real profile. The
            # detector author never gets one (R76): its background world is built by the parent.
            from redflag_sim.world.institution import save_profile

            copy = workspace / ".institution.yaml"
            save_profile(active_profile(), copy)
            env[INSTITUTION_ENV] = str(copy)
        try:
            done = subprocess.run(
                cmd, input=prompt, text=True, capture_output=True, env=env,
                timeout=self.timeout_s, check=False,
            )
        except subprocess.TimeoutExpired:
            raise BackendError(f"codex exec timed out after {self.timeout_s:.0f}s") from None
        if done.returncode != 0:
            tail = "\n".join(done.stderr.strip().splitlines()[-15:])
            raise BackendError(f"codex exec exited with {done.returncode}:\n{tail}")
        return reply.read_text(encoding="utf-8").strip() if reply.is_file() else ""


# --------------------------------------------------------------------- deep agents
@dataclass
class DeepAgentsBackend:
    model: BaseChatModel
    spec: str | None = None
    #: Tokens used by every run of this backend so far (from the models' usage metadata).
    usage: dict[str, int] = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0})

    @property
    def label(self) -> str:
        if self.spec:
            return f"deepagents:{self.spec}"
        name = getattr(self.model, "model_name", None) or getattr(self.model, "model", None)
        return f"deepagents:{name or type(self.model).__name__}"

    def langchain_tools(self, workspace: Path, tools: Sequence[str]) -> list[BaseTool]:
        @tool("run_example")
        def run_example_tool(name: str) -> str:
            """Run examples/<name>.py (e.g. name="positive") and report errors or its declared outcome."""
            return run_example_report(workspace, name)

        @tool("check_detector")
        def check_detector_tool() -> str:
            """Run detector.sql on a sample of ordinary bank activity."""
            return check_detector_report(workspace)

        @tool("run_episode")
        def run_episode_tool() -> str:
            """Build episode.py in the sandbox and check it against slot.json and the cards (never runs a detector)."""
            from redflag_sim.stage_b.tools import run_episode_report

            return run_episode_report(workspace)

        available = {
            "run_example": run_example_tool,
            "check_detector": check_detector_tool,
            "run_episode": run_episode_tool,
        }
        return [available[t] for t in tools]

    def tools_section(self, tools: Sequence[str]) -> str:
        lines = [
            "## Your workspace and tools",
            "",
            (
                "Workspace paths start at `/` (e.g. `/examples/positive.py`). Use `write_file` to "
                "create a file and `edit_file` to change it; `write_file` cannot overwrite."
            ),
        ]
        if tools:
            lines += ["Run code only with these tools:", ""]
            lines += [f"- {TOOL_DESCRIPTIONS[t]}" for t in tools]
        else:
            lines.append("You have no tools that run code.")
        return "\n".join(lines)

    def run(self, *, system_prompt: str, message: str, workspace: Path, tools: Sequence[str]) -> str:
        from deepagents import create_deep_agent
        from deepagents.backends import FilesystemBackend

        agent = create_deep_agent(
            model=self.model,
            tools=self.langchain_tools(workspace, tools),
            system_prompt=f"{system_prompt}\n\n{self.tools_section(tools)}",
            backend=FilesystemBackend(root_dir=workspace, virtual_mode=True),
        )
        state = agent.invoke(
            {"messages": [{"role": "user", "content": message}]},
            config={"recursion_limit": AGENT_RECURSION_LIMIT},
        )
        for reply in state["messages"]:
            meta = getattr(reply, "usage_metadata", None) or {}
            for key in self.usage:
                self.usage[key] += int(meta.get(key) or 0)
        return state["messages"][-1].text


def make_chat_model(spec: str | None = None) -> BaseChatModel:
    """Build the chat model for ``spec`` (``provider:model``) with LangChain's ``init_chat_model``.

    API keys come from each provider's usual environment variable (e.g. OPENAI_API_KEY,
    ANTHROPIC_API_KEY, GOOGLE_API_KEY); local providers such as Ollama need none.
    """
    from langchain.chat_models import init_chat_model

    spec = spec or model_spec()
    provider, name = split_model_spec(spec)
    spec = f"{provider}:{name}"
    kwargs: dict = {}
    if provider == "openai":
        if not os.environ.get("OPENAI_API_KEY"):
            raise BackendError(f"OPENAI_API_KEY is not set (needed for model {spec!r})")
        # Reasoning models accept function tools only on the Responses API.
        kwargs = {"use_responses_api": True, "timeout": MODEL_TIMEOUT_S, "max_retries": MODEL_MAX_RETRIES}
    elif provider in ("anthropic", "google_genai"):
        kwargs = {"timeout": MODEL_TIMEOUT_S, "max_retries": MODEL_MAX_RETRIES}
    elif provider == "ollama":
        # ChatOllama has no timeout field; the bound goes to its HTTP client.
        kwargs = {"client_kwargs": {"timeout": MODEL_TIMEOUT_S}}
    try:
        return init_chat_model(spec, **kwargs)
    except ImportError as exc:
        raise BackendError(
            f"model {spec!r} needs a provider package that is not installed: {exc}. "
            "Install the matching extra, e.g. `uv sync --extra google`."
        ) from exc
    except ValueError as exc:
        raise BackendError(f"cannot build model {spec!r}: {exc}") from exc


def codex_model(spec: str | None = None) -> str:
    """The Codex model name for ``spec``; Codex serves OpenAI models only."""
    spec = spec or model_spec()
    provider, name = split_model_spec(spec)
    if provider != "openai":
        raise BackendError(f"the codex backend runs OpenAI models only; got {spec!r}")
    return name


def backend_name(name: str | None = None) -> str:
    chosen = name or os.environ.get(BACKEND_ENV) or DEFAULT_BACKEND
    if chosen not in BACKENDS:
        raise BackendError(f"unknown backend {chosen!r}; choose one of {BACKENDS}")
    return chosen


def make_backend(name: str | None = None, *, spec: str | None = None) -> AuthorBackend:
    """The configured backend: Deep Agents unless ``name`` or REDFLAG_SIM_BACKEND says ``codex``.

    ``spec`` (``provider:model``) overrides REDFLAG_SIM_MODEL.
    """
    spec = spec or model_spec()
    if backend_name(name) == "deepagents":
        return DeepAgentsBackend(make_chat_model(spec), spec=spec)
    codex_bin = shutil.which("codex")
    if codex_bin is None:
        raise BackendError("the codex CLI is not on PATH (needed by the codex backend)")
    return CodexBackend(model=codex_model(spec), codex_bin=codex_bin)


def as_backend(author: AuthorBackend | BaseChatModel) -> AuthorBackend:
    """Accept a bare chat model (e.g. a scripted test model) as a Deep Agents backend."""
    return DeepAgentsBackend(author) if isinstance(author, BaseChatModel) else author
