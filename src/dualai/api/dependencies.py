from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.browser.driver import BrowserDriver
from dualai.schemas.task import Task


@dataclass
class AgentBundle:
    browser: BrowserDriver
    planner: Planner
    executor: Executor


AgentBuilder = Callable[[Task], AgentBundle]
