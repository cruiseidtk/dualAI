"""/run must emit the 'aborted' event (SSE) and the correct JSON body when
the loop bails out via a safety guard. Complements the happy-path tests."""
from __future__ import annotations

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


def _domain_denied_builder():
    def build(task: Task) -> AgentBundle:
        fb = FakeBrowser(
            initial_page=FakePage(
                url="https://github.com",
                title="GH",
                interactables=[
                    Interactable(index=0, role="button", name="x")
                ],
            )
        )
        planner = Planner(
            llm=FakeLLMClient(
                [
                    Scripted(
                        PlannerDecision,
                        {
                            "thought": "evil",
                            "next_goal": "goto evil",
                            "done": False,
                        },
                    )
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
                                "url": "https://evil.com",
                            }
                        },
                    )
                ]
            )
        )
        return AgentBundle(
            browser=fb,
            planner=planner,
            executor=executor,
            domain_allowlist={"github.com"},
        )

    return build


def _parse_sse(lines) -> list[dict]:
    events: list[dict] = []
    current: str | None = None
    for raw in lines:
        if raw.startswith("event: "):
            current = raw[len("event: ") :]
        elif raw.startswith("data: ") and current is not None:
            events.append(
                {"event": current, "data": json.loads(raw[len("data: ") :])}
            )
            current = None
    return events


def test_run_json_returns_aborted_reason_domain_denied():
    client = TestClient(create_app(builder=_domain_denied_builder()))
    r = client.post(
        "/run", json={"goal": "x"}, headers={"Accept": "application/json"}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "aborted"
    assert body["reason"] == "domain_denied"
    # aborted responses still carry a valid final observation
    assert body["final_observation"]["url"] == "https://github.com"


def test_run_sse_emits_aborted_event_with_reason():
    client = TestClient(create_app(builder=_domain_denied_builder()))
    with client.stream(
        "POST",
        "/run",
        json={"goal": "x"},
        headers={"Accept": "text/event-stream"},
    ) as r:
        events = _parse_sse(r.iter_lines())
    kinds = [e["event"] for e in events]
    assert kinds[-1] == "aborted"
    final = events[-1]["data"]
    assert final["status"] == "aborted"
    assert final["reason"] == "domain_denied"


def test_run_result_round_trips_through_json():
    """Body returned by /run must parse back into a RunResult cleanly."""
    from dualai.schemas.result import RunResult

    client = TestClient(create_app(builder=_domain_denied_builder()))
    body = client.post(
        "/run", json={"goal": "x"}, headers={"Accept": "application/json"}
    ).json()
    parsed = RunResult.model_validate(body)
    assert parsed.status == "aborted"
    assert parsed.reason == "domain_denied"
