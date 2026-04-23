from __future__ import annotations

import os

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
from dualai.schemas.task import Task


def _production_builder(task: Task) -> AgentBundle:
    headless = os.environ.get("DUALAI_HEADLESS", "1") == "1"
    return AgentBundle(
        browser=PlaywrightDriver(
            headless=headless, start_url="https://github.com"
        ),
        planner=Planner(llm=AnthropicLLMClient(model=DEFAULT_MODEL_PLANNER)),
        executor=Executor(llm=AnthropicLLMClient(model=DEFAULT_MODEL_EXECUTOR)),
        domain_allowlist={"github.com"},
    )


def production_app() -> FastAPI:
    return create_app(builder=_production_builder)
