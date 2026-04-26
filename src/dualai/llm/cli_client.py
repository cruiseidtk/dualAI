"""LLM clients that drive external CLI tools (Claude Code, Codex, Gemini)
via subprocess instead of calling an API directly.

Trade-offs vs `AnthropicLLMClient`:
  - Slower (1-3 s process startup per call)
  - No guaranteed structured output → we embed the JSON schema in the
    prompt and retry once on parse/validate failure
  - No real token counts → `estimate_tokens` fallback
  - Authentication is handled by the CLI itself, using whatever it
    finds in env / settings.json. dualAI does NOT strip env vars by
    default — that would silently break Gemini/Codex users whose
    primary auth IS the env key.

Per-client opt-in env stripping: each subclass may set
``strip_env`` to a set of variable names to drop from the subprocess
env. Use sparingly — only when a CLI's "external API key override"
sabotages its own better auth path (Claude Code's subscription).
"""
from __future__ import annotations

import asyncio
import json
import os
from abc import ABC, abstractmethod

from pydantic import BaseModel, ValidationError

from dualai.llm.cli_parsers import estimate_tokens, extract_json_block
from dualai.llm.client import LLMUsage


class CliLLMClient(ABC):
    """Base class for CLI-backed LLM clients.

    Subclasses declare ``cmd`` (list[str] prefix) and ``model_name``, and
    may override ``_extract_text`` to unwrap JSON envelopes.
    Subclasses may set ``strip_env`` to drop env vars from the subprocess
    when those vars sabotage the CLI's preferred auth path.
    """

    cmd: list[str]
    model_name: str
    max_retries: int = 1
    strip_env: frozenset[str] = frozenset()

    async def complete_json[M: BaseModel](
        self,
        *,
        system: str,
        user: str,
        schema: type[M],
        max_tokens: int,
    ) -> tuple[M, LLMUsage]:
        del max_tokens  # CLIs don't expose this
        prompt = _build_prompt(system=system, user=user, schema=schema)
        last_err: Exception | None = None
        for _ in range(self.max_retries + 1):
            raw = await self._invoke(prompt)
            text = self._extract_text(raw)
            try:
                obj_str = extract_json_block(text)
                obj = schema.model_validate_json(obj_str)
            except (ValueError, ValidationError) as e:
                last_err = e
                continue
            return obj, LLMUsage(
                model=self.model_name,
                input_tokens=estimate_tokens(prompt),
                output_tokens=estimate_tokens(text),
            )
        raise RuntimeError(
            f"{self.model_name} CLI failed to produce valid JSON after "
            f"{self.max_retries + 1} attempts: {last_err}"
        )

    def _subprocess_env(self) -> dict[str, str]:
        return {
            k: v for k, v in os.environ.items() if k not in self.strip_env
        }

    async def _invoke(self, prompt: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            *self.cmd,
            prompt,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self._subprocess_env(),
        )
        stdout, stderr = await proc.communicate()
        out_text = stdout.decode(errors="replace")
        err_text = stderr.decode(errors="replace")
        if proc.returncode != 0:
            # Most CLI backends (claude, gemini) emit error details to
            # stdout JSON, not stderr — surface BOTH so the user can
            # actually see why the call failed.
            detail = err_text.strip() or out_text.strip() or "(no output)"
            raise RuntimeError(
                f"{self.cmd[0]} exited {proc.returncode} "
                f"(prompt={len(prompt)} chars): {detail[:1000]}"
            )
        return out_text

    @abstractmethod
    def _extract_text(self, raw: str) -> str:
        """Unwrap the CLI's output envelope (JSON wrapper, etc.) to plain text."""


def _build_prompt(*, system: str, user: str, schema: type[BaseModel]) -> str:
    schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    return (
        f"{system}\n\n"
        f"{user}\n\n"
        f"=== OUTPUT REQUIREMENT ===\n"
        f"Respond with ONLY a single JSON object matching this schema. "
        f"No markdown fence, no prose, no explanation — just the JSON.\n\n"
        f"{schema_json}"
    )


class ClaudeCodeCliClient(CliLLMClient):
    """`claude -p --output-format json "<prompt>"` — Claude Code non-interactive.

    Returns an envelope like `{"type": "result", "result": "...", "usage": {...}}`;
    we pull the inner text out of `result`.

    We strip ``ANTHROPIC_API_KEY`` from the subprocess env: Claude Code
    treats it as an *external API key override* and uses it INSTEAD of
    the user's `claude /login` subscription, so a stale/wrong key in
    ``.env`` silently sabotages an otherwise-working subscription. The
    user picked the ``claude`` backend specifically to use the CLI's
    own auth — they can pick ``--planner api`` if they want the env key.
    """

    cmd = ["claude", "-p", "--output-format", "json"]
    model_name = "claude-code"
    strip_env = frozenset({"ANTHROPIC_API_KEY"})

    def _extract_text(self, raw: str) -> str:
        try:
            envelope = json.loads(raw)
        except json.JSONDecodeError:
            return raw      # fallback: treat as plain text
        if isinstance(envelope, dict) and "result" in envelope:
            return envelope["result"]
        return raw


class CodexCliClient(CliLLMClient):
    """`codex exec --skip-git-repo-check "<prompt>"` — OpenAI Codex CLI
    non-interactive.

    Output is plain text (sometimes wrapped in markdown code fences).
    `extract_json_block` handles both.

    `--skip-git-repo-check` disables Codex's "must be inside a trusted
    git repo" guard. dualai is the only thing writing files, and its
    own filesystem tool jails to `--workdir`; Codex here is purely an
    LLM stand-in and never touches the FS.
    """

    cmd = ["codex", "exec", "--skip-git-repo-check"]
    model_name = "codex-cli"

    def _extract_text(self, raw: str) -> str:
        return raw


class GeminiCliClient(CliLLMClient):
    """`gemini -p "<prompt>"` — Google Gemini CLI non-interactive.

    Plain text output, similar to Codex.
    """

    cmd = ["gemini", "-p"]
    model_name = "gemini-cli"

    def _extract_text(self, raw: str) -> str:
        return raw


BACKENDS: dict[str, type[CliLLMClient]] = {
    "claude": ClaudeCodeCliClient,
    "codex": CodexCliClient,
    "gemini": GeminiCliClient,
}
