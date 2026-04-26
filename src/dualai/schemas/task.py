from pydantic import BaseModel, Field, HttpUrl


class Constraints(BaseModel):
    max_steps: int = Field(default=20, gt=0)
    max_cost_usd: float = Field(default=0.50, gt=0)
    timeout_sec: int = Field(default=180, gt=0)


class Task(BaseModel):
    """A user-given goal plus per-run safety budget.

    ``start_url`` is optional. A pure code/shell task can omit it and
    the executor's browser stays cold (no Chromium spawn). When the
    LLM emits a browser action, it must navigate first via ``goto``.
    """

    goal: str = Field(min_length=1, max_length=4_000)
    start_url: HttpUrl | None = None
    constraints: Constraints = Field(default_factory=Constraints)
