import pytest

from dualai.agents.planner import Planner
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.schemas.observation import Observation
from dualai.schemas.planner import PlannerDecision


def _obs() -> Observation:
    return Observation(step=0, url="https://github.com", title="GitHub", aria_snapshot="")


@pytest.mark.asyncio
async def test_planner_returns_validated_decision():
    llm = FakeLLMClient(
        [
            Scripted(
                schema=PlannerDecision,
                payload={
                    "thought": "start",
                    "next_goal": "go to repo issues page",
                    "done": False,
                },
            ),
        ]
    )
    p = Planner(llm=llm)
    d, usage = await p.decide(goal="open issue", observation=_obs())
    assert d.done is False
    assert d.next_goal == "go to repo issues page"
    assert usage.model == "fake"


@pytest.mark.asyncio
async def test_planner_terminal_done():
    llm = FakeLLMClient(
        [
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
    p = Planner(llm=llm)
    d, _ = await p.decide(goal="open issue", observation=_obs())
    assert d.done
    assert d.result.issue_url.endswith("/issues/1")
