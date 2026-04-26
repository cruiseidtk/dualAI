from pydantic import BaseModel, model_validator
from dualai.schemas._validators import HttpUrlStr


class PlannerResult(BaseModel):
    """What the planner reports when it declares ``done=True``.

    All fields are optional and at least one must be set. The shape
    covers both the original GitHub-issue use case (``issue_url``) and
    general code/shell tasks where there's no URL but there is a
    natural-language summary plus possibly a file path that was
    written/edited.
    """

    issue_url: HttpUrlStr | None = None
    summary: str | None = None
    artifact: str | None = None

    @model_validator(mode="after")
    def _at_least_one_field(self) -> "PlannerResult":
        if not (self.issue_url or self.summary or self.artifact):
            raise ValueError(
                "PlannerResult must set at least one of "
                "issue_url / summary / artifact"
            )
        return self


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
