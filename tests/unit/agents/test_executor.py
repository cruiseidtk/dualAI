import pytest

from dualai.agents.executor import Executor
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.schemas.action import Click
from dualai.schemas.observation import Interactable, Observation


@pytest.mark.asyncio
async def test_executor_returns_action():
    obs = Observation(
        step=1,
        url="https://x",
        title="X",
        interactables=[Interactable(index=0, role="button", name="Submit")],
    )
    llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={"action_payload": {"action": "click", "index": 0}},
            )
        ]
    )
    ex = Executor(llm=llm)
    a, usage = await ex.act(next_goal="click submit", observation=obs)
    assert isinstance(a, Click)
    assert a.index == 0
    assert usage.model == "fake"
