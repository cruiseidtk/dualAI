import json

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.api.app import create_app
from dualai.api.dependencies import AgentBuilder, AgentBundle
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Task
from fastapi.testclient import TestClient

from tests.e2e_mocked.scenarios import github_new_issue_scenario


def _happy_builder() -> AgentBuilder:
    def build(task: Task) -> AgentBundle:
        fb = github_new_issue_scenario()
        planner = Planner(
            llm=FakeLLMClient(
                [
                    Scripted(
                        PlannerDecision,
                        {
                            "thought": "go",
                            "next_goal": "goto new issue",
                            "done": False,
                        },
                    ),
                    Scripted(
                        PlannerDecision,
                        {
                            "thought": "click",
                            "next_goal": "click submit",
                            "done": False,
                        },
                    ),
                    Scripted(
                        PlannerDecision,
                        {
                            "thought": "done",
                            "done": True,
                            "result": {
                                "issue_url": "https://github.com/octocat/hello-world/issues/42"
                            },
                        },
                    ),
                ]
            )
        )
        executor = Executor(
            llm=FakeLLMClient(
                [
                    Scripted(
                        Executor.SCHEMA,
                        {
                            "action_payload": {
                                "action": "goto",
                                "url": "https://github.com/octocat/hello-world/issues/new",
                            }
                        },
                    ),
                    Scripted(
                        Executor.SCHEMA,
                        {"action_payload": {"action": "click", "index": 2}},
                    ),
                ]
            )
        )
        return AgentBundle(
            browser=fb,
            planner=planner,
            executor=executor,
        )

    return build


def test_post_run_json_mode_returns_done():
    app = create_app(builder=_happy_builder())
    client = TestClient(app)
    r = client.post(
        "/run",
        json={"goal": "open issue", "start_url": "https://example.com"},
        headers={"Accept": "application/json"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "done"
    assert body["result"]["issue_url"].endswith("/issues/42")


def test_post_run_sse_streams_steps():
    app = create_app(builder=_happy_builder())
    client = TestClient(app)
    with client.stream(
        "POST",
        "/run",
        json={"goal": "open issue", "start_url": "https://example.com"},
        headers={"Accept": "text/event-stream"},
    ) as r:
        assert r.status_code == 200
        events: list[dict] = []
        current_event: str | None = None
        for raw in r.iter_lines():
            if raw.startswith("event: "):
                current_event = raw[len("event: ") :]
            elif raw.startswith("data: ") and current_event is not None:
                events.append(
                    {"event": current_event, "data": json.loads(raw[len("data: ") :])}
                )
                current_event = None
        kinds = [e["event"] for e in events]
        assert "step" in kinds
        assert kinds[-1] == "done"


def test_post_run_missing_goal_returns_422():
    app = create_app(builder=_happy_builder())
    client = TestClient(app)
    r = client.post("/run", json={})
    assert r.status_code == 422


def test_post_run_empty_goal_returns_422():
    """goal has min_length=1; empty string must be rejected with field path."""
    app = create_app(builder=_happy_builder())
    client = TestClient(app)
    r = client.post("/run", json={"goal": "", "start_url": "https://example.com"})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert any("goal" in str(err.get("loc", [])) for err in detail), detail


def test_post_run_without_start_url_is_accepted():
    """start_url is now optional — pure code/shell tasks may omit it."""
    app = create_app(builder=_happy_builder())
    client = TestClient(app)
    r = client.post("/run", json={"goal": "read README and summarise"})
    assert r.status_code == 200, r.text


def test_post_run_invalid_max_steps_returns_422():
    """constraints.max_steps must be > 0 per Pydantic Field(gt=0)."""
    app = create_app(builder=_happy_builder())
    client = TestClient(app)
    r = client.post(
        "/run",
        json={
            "goal": "open issue",
            "start_url": "https://example.com",
            "constraints": {"max_steps": 0},
        },
    )
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert any("max_steps" in str(err.get("loc", [])) for err in detail), detail
