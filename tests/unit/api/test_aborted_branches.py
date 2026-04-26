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


def _action_loop_builder():
    """Planner keeps saying 'click'; Executor keeps clicking an INVALID
    index → repeated identical FAILURES → action_loop abort.

    (After the safety-valve loosening, action_loop only fires on
    repeated *failures* of the same action. Use a bad index so each
    click is rejected by FakeBrowser.)
    """

    def build(task: Task) -> AgentBundle:
        fb = FakeBrowser(
            initial_page=FakePage(
                url="https://example.com",
                title="Ex",
                interactables=[Interactable(index=0, role="button", name="x")],
            )
        )
        planner = Planner(
            llm=FakeLLMClient(
                [
                    Scripted(
                        PlannerDecision,
                        {"thought": "loop", "next_goal": "click", "done": False},
                    )
                ]
                * 10
            )
        )
        executor = Executor(
            llm=FakeLLMClient(
                [
                    Scripted(
                        Executor.SCHEMA,
                        {"action_payload": {"action": "click", "index": 999}},
                    )
                ]
                * 10
            )
        )
        return AgentBundle(browser=fb, planner=planner, executor=executor)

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


_PAYLOAD = {"goal": "x", "start_url": "https://example.com"}


def test_run_json_returns_aborted_reason_action_loop():
    client = TestClient(create_app(builder=_action_loop_builder()))
    r = client.post("/run", json=_PAYLOAD, headers={"Accept": "application/json"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "aborted"
    assert body["reason"] == "action_loop"
    # aborted responses still carry a valid final observation
    assert body["final_observation"]["url"] == "https://example.com"


def test_run_sse_emits_aborted_event_with_reason():
    client = TestClient(create_app(builder=_action_loop_builder()))
    with client.stream(
        "POST",
        "/run",
        json=_PAYLOAD,
        headers={"Accept": "text/event-stream"},
    ) as r:
        events = _parse_sse(r.iter_lines())
    kinds = [e["event"] for e in events]
    assert kinds[-1] == "aborted"
    final = events[-1]["data"]
    assert final["status"] == "aborted"
    assert final["reason"] == "action_loop"


def test_run_result_round_trips_through_json():
    """Body returned by /run must parse back into a RunResult cleanly."""
    from dualai.schemas.result import RunResult

    client = TestClient(create_app(builder=_action_loop_builder()))
    body = client.post(
        "/run", json=_PAYLOAD, headers={"Accept": "application/json"}
    ).json()
    parsed = RunResult.model_validate(body)
    assert parsed.status == "aborted"
    assert parsed.reason == "action_loop"
