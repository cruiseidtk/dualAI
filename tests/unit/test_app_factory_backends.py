"""Verify _make_llm dispatches to the right backend based on env / override."""

import pytest

from dualai.app_factory import _make_llm
from dualai.llm.anthropic_client import AnthropicLLMClient
from dualai.llm.cli_client import (
    ClaudeCodeCliClient,
    CodexCliClient,
    GeminiCliClient,
)


def test_default_backend_is_api(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-dummy")
    monkeypatch.delenv("DUALAI_PLANNER_CLI", raising=False)
    llm = _make_llm(role="planner")
    assert isinstance(llm, AnthropicLLMClient)


def test_env_var_selects_claude(monkeypatch):
    monkeypatch.setenv("DUALAI_PLANNER_CLI", "claude")
    assert isinstance(_make_llm(role="planner"), ClaudeCodeCliClient)


def test_env_var_selects_codex(monkeypatch):
    monkeypatch.setenv("DUALAI_EXECUTOR_CLI", "codex")
    assert isinstance(_make_llm(role="executor"), CodexCliClient)


def test_env_var_selects_gemini(monkeypatch):
    monkeypatch.setenv("DUALAI_PLANNER_CLI", "gemini")
    assert isinstance(_make_llm(role="planner"), GeminiCliClient)


def test_override_beats_env(monkeypatch):
    monkeypatch.setenv("DUALAI_PLANNER_CLI", "gemini")
    llm = _make_llm(role="planner", override="codex")
    assert isinstance(llm, CodexCliClient)


def test_unknown_backend_raises(monkeypatch):
    monkeypatch.setenv("DUALAI_PLANNER_CLI", "bogus")
    with pytest.raises(ValueError, match="unknown planner backend"):
        _make_llm(role="planner")


def test_planner_and_executor_can_be_different(monkeypatch):
    monkeypatch.setenv("DUALAI_PLANNER_CLI", "claude")
    monkeypatch.setenv("DUALAI_EXECUTOR_CLI", "gemini")
    assert isinstance(_make_llm(role="planner"), ClaudeCodeCliClient)
    assert isinstance(_make_llm(role="executor"), GeminiCliClient)
