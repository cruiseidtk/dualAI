import pytest
from dualai.agents.executor import Executor
from dualai.agents.loop import run_loop
from dualai.agents.planner import Planner
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.schemas.observation import Interactable
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Task


@pytest.mark.e2e_mocked
@pytest.mark.asyncio
async def test_submit_button_removed_causes_clean_failure():
    page = FakePage(
        url="https://github.com/octocat/hello-world/issues/new",
        title="New Issue",
        interactables=[
            Interactable(index=0, role="textbox", name="Title"),
            Interactable(index=1, role="textbox", name="Comment"),
        ],
    )
    fb = FakeBrowser(initial_page=page)

    planner_script = [
        Scripted(
            PlannerDecision,
            {"thought": "submit", "next_goal": "click submit", "done": False},
        )
        for _ in range(5)
    ]
    executor_script = [
        Scripted(
            Executor.SCHEMA,
            {"action_payload": {"action": "click", "index": 99}},
        )
        for _ in range(5)
    ]

    result = await run_loop(
        task=Task(goal="open issue"),
        browser=fb,
        planner=Planner(llm=FakeLLMClient(planner_script)),
        executor=Executor(llm=FakeLLMClient(executor_script)),
        domain_allowlist={"github.com"},
        consecutive_errors_cap=3,
        same_action_repeat=5,
    )
    assert result.status == "aborted"
    assert result.reason == "error_loop"
