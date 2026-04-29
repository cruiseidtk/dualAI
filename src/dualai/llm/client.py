from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass(frozen=True)
class LLMUsage:
    model: str
    input_tokens: int
    output_tokens: int


@runtime_checkable
class LLMClient(Protocol):
    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema: type[ModelT],
        max_tokens: int,
    ) -> tuple[ModelT, LLMUsage]: ...
