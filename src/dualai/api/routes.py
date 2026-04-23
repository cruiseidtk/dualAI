from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Header
from sse_starlette.sse import EventSourceResponse

from dualai.agents.loop import run_loop
from dualai.api.dependencies import AgentBuilder, AgentBundle
from dualai.schemas.task import Task


def build_router(builder: AgentBuilder) -> APIRouter:
    router = APIRouter()

    @router.post("/run")
    async def run(task: Task, accept: str | None = Header(default=None)):
        bundle = builder(task)
        if accept and "text/event-stream" in accept:
            return EventSourceResponse(_stream(task, bundle))
        result = await run_loop(
            task=task,
            browser=bundle.browser,
            planner=bundle.planner,
            executor=bundle.executor,
            domain_allowlist=bundle.domain_allowlist,
        )
        return result.model_dump(mode="json")

    async def _stream(task: Task, bundle: AgentBundle):
        queue: asyncio.Queue[dict] = asyncio.Queue()

        async def runner() -> None:
            try:
                result = await run_loop(
                    task=task,
                    browser=bundle.browser,
                    planner=bundle.planner,
                    executor=bundle.executor,
                    domain_allowlist=bundle.domain_allowlist,
                )
                await queue.put(
                    {"event": "step", "data": {"steps": result.steps}}
                )
                final_event = "done" if result.status == "done" else "aborted"
                await queue.put(
                    {
                        "event": final_event,
                        "data": result.model_dump(mode="json"),
                    }
                )
            except Exception as exc:
                await queue.put(
                    {"event": "error", "data": {"message": str(exc)}}
                )
            finally:
                await queue.put({"event": "__stop__", "data": {}})

        task_handle = asyncio.create_task(runner())
        try:
            while True:
                event = await queue.get()
                if event["event"] == "__stop__":
                    break
                yield {
                    "event": event["event"],
                    "data": json.dumps(event["data"]),
                }
        finally:
            task_handle.cancel()

    return router
