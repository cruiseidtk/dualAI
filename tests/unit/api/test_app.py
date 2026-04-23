from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.api.app import create_app
from dualai.api.dependencies import AgentBundle
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient
from dualai.schemas.task import Task
from fastapi import FastAPI


def _bundle(task: Task) -> AgentBundle:
    fb = FakeBrowser(initial_page=FakePage(url="https://github.com"))
    return AgentBundle(
        browser=fb,
        planner=Planner(llm=FakeLLMClient([])),
        executor=Executor(llm=FakeLLMClient([])),
        domain_allowlist={"github.com"},
    )


def test_create_app_returns_fastapi_with_run_route():
    app = create_app(builder=_bundle)
    assert isinstance(app, FastAPI)
    assert app.title == "dualAI"
    paths = {r.path for r in app.router.routes}
    assert "/run" in paths


def test_agent_bundle_fields_are_set():
    b = _bundle(Task(goal="x"))
    assert b.domain_allowlist == {"github.com"}
    assert isinstance(b.planner, Planner)
    assert isinstance(b.executor, Executor)
