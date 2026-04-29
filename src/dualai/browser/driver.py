from __future__ import annotations

from typing import Protocol, runtime_checkable

from dualai.schemas.action import Action, ActionResult
from dualai.schemas.observation import Observation


@runtime_checkable
class BrowserDriver(Protocol):
    async def start(self) -> None: ...
    async def observe(self, *, step: int) -> Observation: ...
    async def execute(self, action: Action) -> ActionResult: ...
    async def close(self) -> None: ...
