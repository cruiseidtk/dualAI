import pytest
from dualai.agents.executor import Executor
from dualai.agents.loop import run_loop
from dualai.agents.planner import Planner
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.observability.cost import CostTracker, ModelPricing
from dualai.schemas.observation import Interactable
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Task


@pytest.mark.asyncio
async def test_loop_aborts_on_cost_cap():
    fb = FakeBrowser(
        initial_page=FakePage(
            url="https://github.com",
            title="GitHub",
            interactables=[Interactable(index=0, role="button", name="x")],
        )
    )
    planner_llm = FakeLLMClient(
        [
            Scripted(
                schema=PlannerDecision,
                payload={"thought": "x", "next_goal": "y", "done": False},
            )
            for _ in range(5)
        ],
        model="expensive",
    )
    executor_llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={"action_payload": {"action": "noop", "reason": "x"}},
            )
            for _ in range(5)
        ],
        model="expensive",
    )
    tracker = CostTracker(
        cap_usd=0.001,
        pricing={
            "expensive": ModelPricing(
                input_per_mtok=1_000_000, output_per_mtok=1_000_000
            )
        },
    )
    result = await run_loop(
        task=Task(goal="x"),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        domain_allowlist={"github.com"},
        cost_tracker=tracker,
    )
    assert result.status == "aborted"
    assert result.reason == "cost_cap"
    assert result.cost_usd > 0
