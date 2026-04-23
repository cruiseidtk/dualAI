from typing import Annotated, Literal, Union
from pydantic import BaseModel, Field
from dualai.schemas._validators import HttpUrlStr


class Goto(BaseModel):
    action: Literal["goto"] = "goto"
    url: HttpUrlStr


class Click(BaseModel):
    action: Literal["click"] = "click"
    index: int = Field(ge=0)


class TypeText(BaseModel):
    action: Literal["type"] = "type"
    index: int = Field(ge=0)
    text: str
    press_enter: bool = False


class Wait(BaseModel):
    action: Literal["wait"] = "wait"
    for_: Literal["load", "selector"] = Field(default="load", alias="for")
    value: str | None = None
    timeout_ms: int = Field(default=5000, gt=0)

    model_config = {"populate_by_name": True}


class Scroll(BaseModel):
    action: Literal["scroll"] = "scroll"
    direction: Literal["up", "down"] = "down"
    amount: int = 500


class Extract(BaseModel):
    action: Literal["extract"] = "extract"
    index: int = Field(ge=0)
    attr: str = "href"


class Noop(BaseModel):
    action: Literal["noop"] = "noop"
    reason: str


Action = Annotated[
    Union[Goto, Click, TypeText, Wait, Scroll, Extract, Noop],
    Field(discriminator="action"),
]


class ActionResult(BaseModel):
    ok: bool
    action: str
    error: str | None = None
    extracted_value: str | None = None
