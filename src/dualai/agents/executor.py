from __future__ import annotations

from pydantic import BaseModel

from dualai.llm.client import LLMClient, LLMUsage
from dualai.llm.prompts import executor_system, executor_user
from dualai.schemas.action import Action
from dualai.schemas.observation import Observation


class _ExecutorEnvelope(BaseModel):
    action_payload: Action


class Executor:
    SCHEMA = _ExecutorEnvelope

    def __init__(self, *, llm: LLMClient, max_tokens: int = 256) -> None:
        self._llm = llm
        self._max_tokens = max_tokens

    async def act(
        self, *, next_goal: str, observation: Observation
    ) -> tuple[Action, LLMUsage]:
        envelope, usage = await self._llm.complete_json(
            system=executor_system(),
            user=executor_user(next_goal=next_goal, observation=observation),
            schema=_ExecutorEnvelope,
            max_tokens=self._max_tokens,
        )
        return envelope.action_payload, usage
