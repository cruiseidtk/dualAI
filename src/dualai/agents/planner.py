from __future__ import annotations

from dualai.llm.client import LLMClient, LLMUsage
from dualai.llm.prompts import planner_system, planner_user
from dualai.schemas.observation import Observation
from dualai.schemas.planner import PlannerDecision


class Planner:
    def __init__(self, *, llm: LLMClient, max_tokens: int = 512) -> None:
        self._llm = llm
        self._max_tokens = max_tokens

    async def decide(
        self, *, goal: str, observation: Observation
    ) -> tuple[PlannerDecision, LLMUsage]:
        return await self._llm.complete_json(
            system=planner_system(),
            user=planner_user(goal=goal, observation=observation),
            schema=PlannerDecision,
            max_tokens=self._max_tokens,
        )
