"""End-to-end mocked test for the split planner/executor flow.

Mirrors `test_open_issue_happy.py` but drives the same scripted actions
through the IPC-based `run_planner_loop` + `run_executor_loop` pair to
exercise the wire protocol end-to-end.
"""
import asyncio

import pytest

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.agents.split import run_executor_loop, run_planner_loop
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.observability.control import ControlClient, ControlServer
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Task

from tests.e2e_mocked.scenarios import github_new_issue_scenario


def _planner_script() -> list[Scripted]:
    return [
        Scripted(
            PlannerDecision,
            {
                "thought": "navigate",
                "next_goal": "go to new issue page",
                "done": False,
            },
        ),
        Scripted(
            PlannerDecision,
            {"thought": "title", "next_goal": "type title", "done": False},
        ),
        Scripted(
            PlannerDecision,
            {"thought": "body", "next_goal": "type body", "done": False},
        ),
        Scripted(
            PlannerDecision,
            {"thought": "submit", "next_goal": "click submit", "done": False},
        ),
        Scripted(
            PlannerDecision,
            {"thought": "extract", "next_goal": "extract url", "done": False},
        ),
        Scripted(
            PlannerDecision,
            {
                "thought": "done",
                "done": True,
                "result": {
                    "issue_url": (
                        "https://github.com/octocat/hello-world/issues/42"
                    )
                },
            },
        ),
    ]


def _executor_script() -> list[Scripted]:
    return [
        Scripted(
            Executor.SCHEMA,
            {
                "action_payload": {
                    "action": "goto",
                    "url": (
                        "https://github.com/octocat/hello-world/issues/new"
                    ),
                }
            },
        ),
        Scripted(
            Executor.SCHEMA,
            {
                "action_payload": {
                    "action": "type",
                    "index": 0,
                    "text": "Bug: login fails",
                }
            },
        ),
        Scripted(
            Executor.SCHEMA,
            {
                "action_payload": {
                    "action": "type",
                    "index": 1,
                    "text": "clicked the button, nothing happened",
                }
            },
        ),
        Scripted(
            Executor.SCHEMA,
            {"action_payload": {"action": "click", "index": 2}},
        ),
        Scripted(
            Executor.SCHEMA,
            {
                "action_payload": {
                    "action": "extract",
                    "index": 0,
                    "attr": "href",
                }
            },
        ),
    ]


@pytest.mark.e2e_mocked
@pytest.mark.asyncio
async def test_split_mocked_open_issue_happy_path():
    fb = github_new_issue_scenario()

    server = ControlServer()
    port = await server.start()
    client = ControlClient()
    await client.connect(port=port)
    await server.wait_for_planner(timeout=1.0)

    planner = Planner(llm=FakeLLMClient(_planner_script()))
    executor = Executor(llm=FakeLLMClient(_executor_script()))

    def tool_host_factory(_url):
        return fb

    exec_task = asyncio.create_task(
        run_executor_loop(
            executor=executor,
            server=server,
            tool_host_factory=tool_host_factory,
        )
    )
    try:
        result = await asyncio.wait_for(
            run_planner_loop(
                task=Task(
                    goal="open a bug issue on octocat/hello-world",
                    start_url="https://example.com",
                ),
                planner=planner,
                client=client,
            ),
            timeout=3.0,
        )
        await asyncio.wait_for(exec_task, timeout=1.0)
    finally:
        await client.close()
        await server.stop()

    assert result.status == "done"
    assert result.result is not None
    assert result.result.issue_url.endswith("/issues/42")
    assert result.steps == 5
