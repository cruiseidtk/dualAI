from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from dualai.schemas.observation import Observation
from dualai.schemas.planner import PlannerResult


class RunResult(BaseModel):
    status: Literal["done", "aborted"]
    reason: str = ""
    result: PlannerResult | None = None
    steps: int = 0
    cost_usd: float = 0.0
    final_observation: Observation | None = None
