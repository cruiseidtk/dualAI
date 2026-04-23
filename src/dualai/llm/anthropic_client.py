from __future__ import annotations

import os

from anthropic import AsyncAnthropic
from pydantic import BaseModel

DEFAULT_MODEL_PLANNER = "claude-haiku-4-5-20251001"
DEFAULT_MODEL_EXECUTOR = "claude-sonnet-4-6"


class AnthropicLLMClient:
    def __init__(self, model: str, api_key: str | None = None) -> None:
        self._model = model
        self._client = AsyncAnthropic(
            api_key=api_key or os.environ["ANTHROPIC_API_KEY"]
        )

    async def complete_json[M: BaseModel](
        self,
        *,
        system: str,
        user: str,
        schema: type[M],
        max_tokens: int,
    ) -> M:
        tool = {
            "name": "emit",
            "description": "Emit structured JSON output.",
            "input_schema": schema.model_json_schema(),
        }
        msg = await self._client.messages.create(
            model=self._model,
            system=system,
            max_tokens=max_tokens,
            tools=[tool],
            tool_choice={"type": "tool", "name": "emit"},
            messages=[{"role": "user", "content": user}],
        )
        for block in msg.content:
            if block.type == "tool_use" and block.name == "emit":
                return schema.model_validate(block.input)
        raise RuntimeError(
            f"model did not emit structured output: {msg.content!r}"
        )
