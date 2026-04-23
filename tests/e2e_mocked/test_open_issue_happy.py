import pytest
from dualai.agents.executor import Executor
from dualai.agents.loop import run_loop
from dualai.agents.planner import Planner
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Task

from tests.e2e_mocked.scenarios import github_new_issue_scenario


@pytest.mark.e2e_mocked
@pytest.mark.asyncio
async def test_mocked_open_issue_happy_path():
    fb = github_new_issue_scenario()

    planner_script = [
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
                    "issue_url": "https://github.com/octocat/hello-world/issues/42"
                },
            },
        ),
    ]
    executor_script = [
        Scripted(
            Executor.SCHEMA,
            {
                "action_payload": {
                    "action": "goto",
                    "url": "https://github.com/octocat/hello-world/issues/new",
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

    result = await run_loop(
        task=Task(goal="open a bug issue on octocat/hello-world"),
        browser=fb,
        planner=Planner(llm=FakeLLMClient(planner_script)),
        executor=Executor(llm=FakeLLMClient(executor_script)),
        domain_allowlist={"github.com"},
    )
    assert result.status == "done"
    assert result.result.issue_url.endswith("/issues/42")
