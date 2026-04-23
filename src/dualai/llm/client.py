from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel


@runtime_checkable
class LLMClient(Protocol):
    async def complete_json[M: BaseModel](
        self,
        *,
        system: str,
        user: str,
        schema: type[M],
        max_tokens: int,
    ) -> M: ...
