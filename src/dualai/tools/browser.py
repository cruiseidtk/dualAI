"""BrowserTool — lazy adapter around any underlying ``BrowserDriver``.

The wrapped driver (``PlaywrightDriver`` in production, ``FakeBrowser``
in tests) is only ``start()``-ed on the first browser action. If a run
never asks for the browser, no Chromium process spawns and ``observe()``
returns an empty page state.

This adapter also satisfies ``BrowserHost`` (it has ``observe``), so the
Router will pick it up as the source of page observations.
"""
from __future__ import annotations

from dualai.browser.driver import BrowserDriver
from dualai.schemas.action import Action
from dualai.schemas.action import ActionResult as AR
from dualai.schemas.action import BROWSER_ACTIONS
from dualai.schemas.observation import Observation


class BrowserTool:
    handles = BROWSER_ACTIONS

    def __init__(self, *, driver: BrowserDriver) -> None:
        self._driver = driver
        self._started = False

    async def _ensure_started(self) -> None:
        if not self._started:
            await self._driver.start()
            self._started = True

    async def execute(self, action: Action) -> AR:
        if action.action not in self.handles:
            return AR(
                ok=False,
                action=action.action,
                error=f"BrowserTool cannot execute {action.action!r}",
            )
        await self._ensure_started()
        return await self._driver.execute(action)

    async def observe(self, *, step: int) -> Observation:
        if not self._started:
            return Observation(
                step=step, url="", title="(browser not yet started)"
            )
        return await self._driver.observe(step=step)

    async def close(self) -> None:
        if self._started:
            await self._driver.close()
            self._started = False
