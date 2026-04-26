from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.api.app import create_app
from dualai.api.dependencies import AgentBundle
from dualai.browser.playwright_driver import PlaywrightDriver
from dualai.llm.anthropic_client import (
    DEFAULT_MODEL_EXECUTOR,
    DEFAULT_MODEL_PLANNER,
    AnthropicLLMClient,
)
from dualai.llm.cli_client import BACKENDS as CLI_BACKENDS
from dualai.llm.client import LLMClient
from dualai.schemas.task import Task
from dualai.tools.browser import BrowserTool
from dualai.tools.filesystem import FilesystemTool
from dualai.tools.host import Router
from dualai.tools.shell import ShellTool


def _make_llm(*, role: str, override: str | None = None) -> LLMClient:
    """Pick the LLM backend for a given role.

    Precedence: explicit ``override`` arg (from CLI flag)
                > env var ``DUALAI_{ROLE}_CLI``
                > ``"api"`` default (AnthropicLLMClient).
    """
    backend = override or os.environ.get(f"DUALAI_{role.upper()}_CLI", "api")
    if backend == "api":
        model = (
            DEFAULT_MODEL_PLANNER if role == "planner" else DEFAULT_MODEL_EXECUTOR
        )
        return AnthropicLLMClient(model=model)
    if backend in CLI_BACKENDS:
        return CLI_BACKENDS[backend]()
    raise ValueError(
        f"unknown {role} backend: {backend!r}. "
        f"valid: api, {', '.join(CLI_BACKENDS)}"
    )


def make_tool_host(
    *, start_url: str | None, workdir: Path | None = None
) -> Router:
    """Build the multi-tool Router used by Executor.

    ``start_url=None`` keeps the browser cold; the LLM must `goto` first
    before any other browser action will work.
    ``workdir`` defaults to the process CWD.
    """
    if workdir is None:
        workdir = Path.cwd()
    headless = os.environ.get("DUALAI_HEADLESS", "1") == "1"
    # PlaywrightDriver still requires a non-empty start_url. When the
    # task didn't supply one, give it a harmless about:blank-equivalent.
    initial_url = start_url or "about:blank"
    driver = PlaywrightDriver(headless=headless, start_url=initial_url)
    return Router(
        tools=[
            BrowserTool(driver=driver),
            ShellTool(workdir=workdir),
            FilesystemTool(workdir=workdir),
        ]
    )


def _production_builder(
    task: Task,
    *,
    planner_backend: str | None = None,
    executor_backend: str | None = None,
) -> AgentBundle:
    host = make_tool_host(
        start_url=str(task.start_url) if task.start_url else None
    )
    return AgentBundle(
        browser=host,
        planner=Planner(
            llm=_make_llm(role="planner", override=planner_backend)
        ),
        executor=Executor(
            llm=_make_llm(role="executor", override=executor_backend)
        ),
    )


def production_app() -> FastAPI:
    return create_app(builder=_production_builder)
