from pydantic import BaseModel, Field


class Constraints(BaseModel):
    max_steps: int = Field(default=20, gt=0)
    max_cost_usd: float = Field(default=0.50, gt=0)
    timeout_sec: int = Field(default=180, gt=0)


class Task(BaseModel):
    goal: str = Field(min_length=1)
    constraints: Constraints = Field(default_factory=Constraints)
