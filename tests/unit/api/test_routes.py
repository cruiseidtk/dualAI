import json

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.api.app import create_app
from dualai.api.dependencies import AgentBundle
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.schemas.observation import Interactable
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Task
from fastapi.testclient import TestClient


def _page() -> FakePage:
    return FakePage(
        url="https://github.com",
        title="GitHub",
        interactables=[Interactable(index=0, role="button", name="x")],
    )


def _done_bundle_builder():
    def build(task: Task) -> AgentBundle:
        planner = Planner(
            llm=FakeLLMClient(
                [
                    Scripted(
                        PlannerDecision,
                        {
                            "thought": "done",
                            "done": True,
                            "result": {
                                "issue_url": "https://github.com/o/r/issues/1"
                            },
                        },
                    )
                ]
            )
        )
        executor = Executor(llm=FakeLLMClient([]))
        return AgentBundle(
            browser=FakeBrowser(initial_page=_page()),
            planner=planner,
            executor=executor,
        )

    return build


def _error_bundle_builder():
    def build(task: Task) -> AgentBundle:
        planner = Planner(llm=FakeLLMClient([]))
        executor = Executor(llm=FakeLLMClient([]))
        return AgentBundle(
            browser=FakeBrowser(initial_page=_page()),
            planner=planner,
            executor=executor,
        )

    return build


def test_run_json_returns_done():
    client = TestClient(create_app(builder=_done_bundle_builder()))
    r = client.post(
        "/run", json={"goal": "x", "start_url": "https://example.com"}, headers={"Accept": "application/json"}
    )
    assert r.status_code == 200
    assert r.json()["status"] == "done"


def test_run_sse_yields_done_event():
    client = TestClient(create_app(builder=_done_bundle_builder()))
    with client.stream(
        "POST",
        "/run",
        json={"goal": "x", "start_url": "https://example.com"},
        headers={"Accept": "text/event-stream"},
    ) as r:
        assert r.status_code == 200
        events = []
        current = None
        for raw in r.iter_lines():
            if raw.startswith("event: "):
                current = raw[len("event: ") :]
            elif raw.startswith("data: ") and current:
                events.append(
                    {"event": current, "data": json.loads(raw[len("data: ") :])}
                )
                current = None
        assert [e["event"] for e in events][-1] == "done"


def test_run_sse_error_event_when_runner_crashes():
    # FakeLLMClient with empty script causes AssertionError inside runner
    client = TestClient(create_app(builder=_error_bundle_builder()))
    with client.stream(
        "POST",
        "/run",
        json={"goal": "x", "start_url": "https://example.com"},
        headers={"Accept": "text/event-stream"},
    ) as r:
        events = []
        current = None
        for raw in r.iter_lines():
            if raw.startswith("event: "):
                current = raw[len("event: ") :]
            elif raw.startswith("data: ") and current:
                events.append(
                    {"event": current, "data": json.loads(raw[len("data: ") :])}
                )
                current = None
        kinds = [e["event"] for e in events]
        assert "error" in kinds


def test_run_missing_goal_is_422():
    client = TestClient(create_app(builder=_done_bundle_builder()))
    r = client.post("/run", json={})
    assert r.status_code == 422
