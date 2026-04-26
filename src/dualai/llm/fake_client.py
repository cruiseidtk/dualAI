from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from dualai.llm.client import LLMUsage


@dataclass
class Scripted:
    schema: type[BaseModel]
    payload: dict[str, Any]


class FakeLLMClient:
    def __init__(self, script: list[Scripted], model: str = "fake") -> None:
        self._script = list(script)
        self._model = model

    async def complete_json[M: BaseModel](
        self,
        *,
        system: str,
        user: str,
        schema: type[M],
        max_tokens: int,
    ) -> tuple[M, LLMUsage]:
        assert self._script, "FakeLLMClient script exhausted"
        head = self._script.pop(0)
        assert head.schema is schema, (
            f"expected {head.schema.__name__}, got {schema.__name__}"
        )
        parsed = schema.model_validate(head.payload)
        usage = LLMUsage(
            model=self._model,
            input_tokens=max(1, len(user) // 4),
            output_tokens=64,
        )
        return parsed, usage
