import pytest
from pydantic import BaseModel

from dualai.llm.fake_client import FakeLLMClient, Scripted


class _Out(BaseModel):
    x: int


@pytest.mark.asyncio
async def test_returns_scripted_values_in_order():
    c = FakeLLMClient(
        [
            Scripted(schema=_Out, payload={"x": 1}),
            Scripted(schema=_Out, payload={"x": 2}),
        ]
    )
    a, a_usage = await c.complete_json(system="s", user="u", schema=_Out, max_tokens=100)
    b, b_usage = await c.complete_json(system="s", user="u", schema=_Out, max_tokens=100)
    assert a.x == 1 and b.x == 2
    assert a_usage.model == "fake"
    assert b_usage.output_tokens == 64


@pytest.mark.asyncio
async def test_raises_when_script_exhausted():
    c = FakeLLMClient([])
    with pytest.raises(AssertionError):
        await c.complete_json(system="s", user="u", schema=_Out, max_tokens=100)
