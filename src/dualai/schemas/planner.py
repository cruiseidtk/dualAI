from pydantic import BaseModel, model_validator
from dualai.schemas._validators import HttpUrlStr


class PlannerResult(BaseModel):
    issue_url: HttpUrlStr


class PlannerDecision(BaseModel):
    thought: str
    next_goal: str | None = None
    done: bool = False
    result: PlannerResult | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> "PlannerDecision":
        if self.done and self.result is None:
            raise ValueError("done decision must include result")
        if not self.done and not self.next_goal:
            raise ValueError("in-progress decision must include next_goal")
        return self
