import pytest
from dualai.agents.executor import Executor
from dualai.agents.loop import run_loop
from dualai.agents.planner import Planner
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.schemas.observation import Interactable
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Constraints, Task


def _page() -> FakePage:
    return FakePage(
        url="https://github.com/o/r/issues/new",
        title="New Issue",
        interactables=[Interactable(index=0, role="button", name="Submit")],
        extractables={0: {"href": "https://github.com/o/r/issues/1"}},
    )


@pytest.mark.asyncio
async def test_loop_reaches_done():
    dest = FakePage(
        url="https://github.com/o/r/issues/1", title="Issue 1", interactables=[]
    )
    fb = FakeBrowser(initial_page=_page(), transitions={("click", 0): dest})
    planner_llm = FakeLLMClient(
        [
            Scripted(
                schema=PlannerDecision,
                payload={
                    "thought": "click submit",
                    "next_goal": "click the submit button",
                    "done": False,
                },
            ),
            Scripted(
                schema=PlannerDecision,
                payload={
                    "thought": "done",
                    "done": True,
                    "result": {"issue_url": "https://github.com/o/r/issues/1"},
                },
            ),
        ]
    )
    executor_llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={"action_payload": {"action": "click", "index": 0}},
            ),
        ]
    )
    result = await run_loop(
        task=Task(goal="open issue"),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        domain_allowlist={"github.com"},
    )
    assert result.status == "done"
    assert result.result.issue_url.endswith("/issues/1")
    assert result.steps >= 1


@pytest.mark.asyncio
async def test_loop_aborts_on_max_steps():
    fb = FakeBrowser(initial_page=_page())
    planner_llm = FakeLLMClient(
        [
            Scripted(
                schema=PlannerDecision,
                payload={
                    "thought": "loop",
                    "next_goal": "click submit",
                    "done": False,
                },
            )
            for _ in range(10)
        ]
    )
    executor_llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={
                    "action_payload": {"action": "noop", "reason": "re-observe"}
                },
            )
            for _ in range(10)
        ]
    )
    result = await run_loop(
        task=Task(
            goal="x",
            constraints=Constraints(max_steps=2, max_cost_usd=10, timeout_sec=60),
        ),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        domain_allowlist={"github.com"},
    )
    assert result.status == "aborted"
    assert result.reason == "max_steps"


@pytest.mark.asyncio
async def test_loop_aborts_on_domain_denied():
    fb = FakeBrowser(initial_page=_page())
    planner_llm = FakeLLMClient(
        [
            Scripted(
                schema=PlannerDecision,
                payload={
                    "thought": "go evil",
                    "next_goal": "goto evil",
                    "done": False,
                },
            ),
        ]
    )
    executor_llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={
                    "action_payload": {"action": "goto", "url": "https://evil.com"}
                },
            ),
        ]
    )
    result = await run_loop(
        task=Task(goal="x"),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        domain_allowlist={"github.com"},
    )
    assert result.status == "aborted"
    assert result.reason == "domain_denied"


@pytest.mark.asyncio
async def test_loop_aborts_on_same_action_repeat():
    fb = FakeBrowser(initial_page=_page())
    planner_llm = FakeLLMClient(
        [
            Scripted(
                schema=PlannerDecision,
                payload={"thought": "loop", "next_goal": "click", "done": False},
            )
            for _ in range(5)
        ]
    )
    executor_llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={"action_payload": {"action": "click", "index": 0}},
            )
            for _ in range(5)
        ]
    )
    result = await run_loop(
        task=Task(goal="x"),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        domain_allowlist={"github.com"},
        same_action_repeat=3,
    )
    assert result.status == "aborted"
    assert result.reason == "action_loop"
