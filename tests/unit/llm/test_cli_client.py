from __future__ import annotations

import pytest
from dualai.llm import cli_client as mod
from dualai.llm.cli_client import (
    BACKENDS,
    ClaudeCodeCliClient,
    CodexCliClient,
    GeminiCliClient,
)
from pydantic import BaseModel


class Shape(BaseModel):
    name: str
    size: int


class _FakeProc:
    def __init__(self, *, stdout: bytes, stderr: bytes = b"", code: int = 0):
        self._stdout = stdout
        self._stderr = stderr
        self.returncode = code

    async def communicate(self):
        return self._stdout, self._stderr


def _patch_subprocess(monkeypatch, outputs):
    """outputs: list of _FakeProc (or bytes) returned in sequence."""
    queue = list(outputs)

    async def fake_exec(*args, **kwargs):
        item = queue.pop(0)
        if isinstance(item, (bytes, bytearray)):
            return _FakeProc(stdout=bytes(item))
        return item

    monkeypatch.setattr(mod.asyncio, "create_subprocess_exec", fake_exec)
    return queue


@pytest.mark.asyncio
async def test_claude_cli_unwraps_envelope_and_validates(monkeypatch):
    envelope = b'{"type":"result","result":"{\\"name\\":\\"box\\",\\"size\\":3}"}'
    _patch_subprocess(monkeypatch, [envelope])
    client = ClaudeCodeCliClient()
    obj, usage = await client.complete_json(
        system="sys", user="usr", schema=Shape, max_tokens=100
    )
    assert obj == Shape(name="box", size=3)
    assert usage.model == "claude-code"
    assert usage.input_tokens > 0


def test_codex_cli_skips_git_repo_check():
    """Codex's safety guard rejects non-git cwds. dualai jails fs/shell
    tools itself, so the check just blocks legitimate non-git workdirs."""
    assert "--skip-git-repo-check" in CodexCliClient.cmd


@pytest.mark.asyncio
async def test_codex_cli_parses_plain_json(monkeypatch):
    _patch_subprocess(monkeypatch, [b'{"name":"ball","size":1}'])
    client = CodexCliClient()
    obj, usage = await client.complete_json(
        system="sys", user="usr", schema=Shape, max_tokens=100
    )
    assert obj == Shape(name="ball", size=1)
    assert usage.model == "codex-cli"


@pytest.mark.asyncio
async def test_gemini_cli_parses_markdown_fence(monkeypatch):
    _patch_subprocess(
        monkeypatch,
        [b'Sure!\n```json\n{"name":"cup","size":2}\n```\nDone.'],
    )
    client = GeminiCliClient()
    obj, _ = await client.complete_json(
        system="sys", user="usr", schema=Shape, max_tokens=100
    )
    assert obj == Shape(name="cup", size=2)


@pytest.mark.asyncio
async def test_retry_on_invalid_json_then_succeed(monkeypatch):
    """First call returns garbage, second returns valid JSON."""
    _patch_subprocess(
        monkeypatch,
        [b"not json at all", b'{"name":"x","size":1}'],
    )
    client = CodexCliClient()
    obj, _ = await client.complete_json(
        system="s", user="u", schema=Shape, max_tokens=50
    )
    assert obj == Shape(name="x", size=1)


@pytest.mark.asyncio
async def test_raises_after_all_retries_exhausted(monkeypatch):
    _patch_subprocess(monkeypatch, [b"garbage 1", b"garbage 2"])
    client = CodexCliClient()
    with pytest.raises(RuntimeError, match="failed to produce valid JSON"):
        await client.complete_json(
            system="s", user="u", schema=Shape, max_tokens=50
        )


@pytest.mark.asyncio
async def test_nonzero_exit_raises(monkeypatch):
    _patch_subprocess(
        monkeypatch,
        [_FakeProc(stdout=b"", stderr=b"not logged in", code=2)],
    )
    client = CodexCliClient()
    with pytest.raises(RuntimeError, match="exited 2.*not logged in"):
        await client.complete_json(
            system="s", user="u", schema=Shape, max_tokens=50
        )


@pytest.mark.asyncio
async def test_nonzero_exit_surfaces_stdout_when_stderr_empty(monkeypatch):
    """Claude Code emits errors to stdout JSON, not stderr. The error
    must still bubble up to the user — empty-stderr crashes are useless."""
    payload = b'{"is_error":true,"result":"prompt too large"}'
    _patch_subprocess(
        monkeypatch,
        [_FakeProc(stdout=payload, stderr=b"", code=1)],
    )
    client = CodexCliClient()
    with pytest.raises(RuntimeError, match="prompt too large"):
        await client.complete_json(
            system="s", user="u", schema=Shape, max_tokens=50
        )


@pytest.mark.asyncio
async def test_subprocess_passes_env_through_by_default(monkeypatch):
    """Default behaviour: every env var (including LLM API keys) is
    forwarded to the CLI subprocess. Stripping is opt-in per client
    via ``strip_env`` — necessary because some CLIs (Gemini, Codex)
    use the env API key as their PRIMARY auth, so naive stripping
    breaks them."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-anything")
    monkeypatch.setenv("GEMINI_API_KEY", "g-anything")
    monkeypatch.setenv("PATH", "/usr/bin")

    captured: dict = {}

    async def fake_exec(*args, **kwargs):
        captured["env"] = kwargs.get("env")
        return _FakeProc(stdout=b'{"name":"x","size":1}')

    monkeypatch.setattr(mod.asyncio, "create_subprocess_exec", fake_exec)

    client = GeminiCliClient()  # default strip_env is empty
    await client.complete_json(
        system="s", user="u", schema=Shape, max_tokens=50
    )
    env = captured["env"]
    assert env["GEMINI_API_KEY"] == "g-anything"
    assert env["ANTHROPIC_API_KEY"] == "sk-anything"
    assert env["PATH"] == "/usr/bin"


@pytest.mark.asyncio
async def test_subprocess_strips_only_declared_env_vars(monkeypatch):
    """A client that opts in via ``strip_env`` drops only those keys."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-bogus")
    monkeypatch.setenv("GEMINI_API_KEY", "g-keep")

    captured: dict = {}

    async def fake_exec(*args, **kwargs):
        captured["env"] = kwargs.get("env")
        return _FakeProc(stdout=b'{"name":"x","size":1}')

    monkeypatch.setattr(mod.asyncio, "create_subprocess_exec", fake_exec)

    class _StrippingClient(GeminiCliClient):
        strip_env = frozenset({"ANTHROPIC_API_KEY"})

    client = _StrippingClient()
    await client.complete_json(
        system="s", user="u", schema=Shape, max_tokens=50
    )
    env = captured["env"]
    assert "ANTHROPIC_API_KEY" not in env
    assert env["GEMINI_API_KEY"] == "g-keep"


@pytest.mark.asyncio
async def test_claude_client_strips_anthropic_api_key(monkeypatch):
    """Concrete: the production claude client must drop ANTHROPIC_API_KEY
    so a stale .env key cannot 401-sabotage the user's subscription."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-stale-bogus")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-keep")
    monkeypatch.setenv("GEMINI_API_KEY", "g-keep")

    captured: dict = {}
    envelope = b'{"type":"result","result":"{\\"name\\":\\"x\\",\\"size\\":1}"}'

    async def fake_exec(*args, **kwargs):
        captured["env"] = kwargs.get("env")
        return _FakeProc(stdout=envelope)

    monkeypatch.setattr(mod.asyncio, "create_subprocess_exec", fake_exec)
    client = ClaudeCodeCliClient()
    await client.complete_json(
        system="s", user="u", schema=Shape, max_tokens=50
    )
    env = captured["env"]
    assert "ANTHROPIC_API_KEY" not in env
    # other CLIs' keys must NOT be touched
    assert env["OPENAI_API_KEY"] == "sk-openai-keep"
    assert env["GEMINI_API_KEY"] == "g-keep"


@pytest.mark.asyncio
async def test_schema_mismatch_triggers_retry(monkeypatch):
    """Valid JSON but wrong schema → pydantic ValidationError → retry."""
    _patch_subprocess(
        monkeypatch,
        [b'{"wrong_field": 1}', b'{"name":"x","size":2}'],
    )
    client = CodexCliClient()
    obj, _ = await client.complete_json(
        system="s", user="u", schema=Shape, max_tokens=50
    )
    assert obj == Shape(name="x", size=2)


def test_backends_registry_has_three():
    assert set(BACKENDS) == {"claude", "codex", "gemini"}
    assert BACKENDS["claude"] is ClaudeCodeCliClient
    assert BACKENDS["codex"] is CodexCliClient
    assert BACKENDS["gemini"] is GeminiCliClient
