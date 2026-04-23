from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel


@dataclass
class Scripted:
    schema: type[BaseModel]
    payload: dict[str, Any]


class FakeLLMClient:
    def __init__(self, script: list[Scripted]) -> None:
        self._script = list(script)

    async def complete_json[M: BaseModel](
        self,
        *,
        system: str,
        user: str,
        schema: type[M],
        max_tokens: int,
    ) -> M:
        assert self._script, "FakeLLMClient script exhausted"
        head = self._script.pop(0)
        assert head.schema is schema, (
            f"expected {head.schema.__name__}, got {schema.__name__}"
        )
        return schema.model_validate(head.payload)
