from __future__ import annotations

from fastapi import FastAPI

from dualai.api.dependencies import AgentBuilder
from dualai.api.routes import build_router


def create_app(*, builder: AgentBuilder) -> FastAPI:
    app = FastAPI(title="dualAI", version="0.1.0")
    app.include_router(build_router(builder))
    return app
