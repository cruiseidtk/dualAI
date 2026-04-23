import pytest
from dualai.llm.anthropic_client import (
    DEFAULT_MODEL_EXECUTOR,
    DEFAULT_MODEL_PLANNER,
    AnthropicLLMClient,
)
from pydantic import BaseModel


class _Out(BaseModel):
    x: int


def test_default_models_are_configured():
    assert DEFAULT_MODEL_PLANNER.startswith("claude-haiku")
    assert DEFAULT_MODEL_EXECUTOR.startswith("claude-sonnet")


def test_constructor_requires_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(KeyError):
        AnthropicLLMClient(model=DEFAULT_MODEL_PLANNER)


def test_constructor_accepts_explicit_key():
    client = AnthropicLLMClient(model=DEFAULT_MODEL_PLANNER, api_key="sk-ant-x")
    assert client._model == DEFAULT_MODEL_PLANNER


class _FakeTextBlock:
    type = "text"


class _FakeToolUseBlock:
    type = "tool_use"
    name = "emit"
    input = {"x": 7}


class _FakeUsage:
    input_tokens = 100
    output_tokens = 10


class _FakeMessage:
    content = [_FakeTextBlock(), _FakeToolUseBlock()]
    usage = _FakeUsage()


class _FakeMessages:
    async def create(self, **kwargs):
        return _FakeMessage()


class _FakeAsyncAnthropic:
    def __init__(self, *a, **kw):
        self.messages = _FakeMessages()


@pytest.mark.asyncio
async def test_complete_json_parses_tool_use_block(monkeypatch):
    monkeypatch.setattr(
        "dualai.llm.anthropic_client.AsyncAnthropic", _FakeAsyncAnthropic
    )
    c = AnthropicLLMClient(model="fake-model", api_key="k")
    result, usage = await c.complete_json(
        system="s", user="u", schema=_Out, max_tokens=100
    )
    assert result.x == 7
    assert usage.model == "fake-model"
    assert usage.input_tokens == 100
    assert usage.output_tokens == 10


class _FakeMessageNoTool:
    content = [_FakeTextBlock()]
    usage = _FakeUsage()


class _FakeMessagesNoTool:
    async def create(self, **kwargs):
        return _FakeMessageNoTool()


class _FakeAsyncAnthropicNoTool:
    def __init__(self, *a, **kw):
        self.messages = _FakeMessagesNoTool()


@pytest.mark.asyncio
async def test_complete_json_raises_when_tool_use_missing(monkeypatch):
    monkeypatch.setattr(
        "dualai.llm.anthropic_client.AsyncAnthropic",
        _FakeAsyncAnthropicNoTool,
    )
    c = AnthropicLLMClient(model="fake-model", api_key="k")
    with pytest.raises(RuntimeError, match="did not emit"):
        await c.complete_json(system="s", user="u", schema=_Out, max_tokens=100)
