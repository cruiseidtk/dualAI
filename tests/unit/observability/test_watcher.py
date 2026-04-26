from __future__ import annotations

import asyncio
import json

import pytest
from dualai.observability.broadcast import EventBroadcaster
from dualai.observability.watcher import ROLE_FILTERS, render, run_watcher


def test_render_planner_includes_next_goal_and_thought():
    out = render(
        {"type": "planner", "step": 2, "thought": "hmm", "next_goal": "click x"}
    )
    assert out is not None
    assert "step 2" in out
    assert "click x" in out
    assert "hmm" in out


def test_render_executor_shows_action_fields():
    out = render(
        {
            "type": "executor",
            "step": 3,
            "action": {"action": "click", "index": 5},
        }
    )
    assert out is not None
    assert "step 3" in out
    assert "click" in out
    assert "index=5" in out


def test_render_action_result_ok_vs_fail():
    ok = render({"type": "action_result", "step": 1, "ok": True})
    bad = render(
        {"type": "action_result", "step": 1, "ok": False, "error": "boom"}
    )
    assert ok and "ok" in ok
    assert bad and "fail" in bad and "boom" in bad


def test_render_done_and_aborted():
    assert "done" in render({"type": "done", "step": 4, "result": {}})
    assert "aborted" in render({"type": "aborted", "reason": "timeout"})


def test_render_returns_none_for_unknown_type():
    assert render({"type": "weird"}) is None


def test_render_executor_recv_start_shows_goal():
    out = render(
        {
            "type": "executor_recv_start",
            "step": 0,
            "goal": "open issue",
            "start_url": "https://example.com",
        }
    )
    assert out is not None
    assert "open issue" in out


def test_render_executor_recv_goal_shows_next_goal():
    out = render(
        {"type": "executor_recv_goal", "step": 1, "next_goal": "click submit"}
    )
    assert out is not None
    assert "click submit" in out
    assert "step 1" in out


def test_render_executor_recv_end_marker():
    out = render(
        {"type": "executor_recv_end", "step": 2, "status": "done"}
    )
    assert out is not None
    assert "end" in out.lower()


def test_render_executor_fault_shows_error():
    out = render(
        {"type": "executor_fault", "step": 3, "error": "backend exploded"}
    )
    assert out is not None
    assert "backend exploded" in out
    assert "fault" in out.lower()


def test_role_filters_contract():
    assert ROLE_FILTERS["planner"] == {"planner", "done", "aborted"}
    assert ROLE_FILTERS["executor"] == {
        "executor",
        "executor_recv_start",
        "executor_recv_goal",
        "executor_recv_end",
        "executor_fault",
        "action_result",
        "done",
        "aborted",
    }
    assert ROLE_FILTERS[None] is None


@pytest.mark.asyncio
async def test_watcher_filters_by_role(capsys):
    """End-to-end: broadcaster + watcher with role filter."""
    b = EventBroadcaster()
    port = await b.start()

    # Run watcher in background; publish a mixed batch; close connections.
    task = asyncio.create_task(run_watcher(port=port, role="planner"))
    await asyncio.sleep(0.05)   # let watcher connect

    await b.publish({"type": "planner", "step": 0, "next_goal": "go"})
    await b.publish({"type": "executor", "step": 0, "action": {"action": "click"}})
    await b.publish({"type": "done", "step": 1, "result": None})
    await asyncio.sleep(0.05)

    await b.stop()              # closes subscriber → watcher exits
    rc = await task
    assert rc == 0

    out = capsys.readouterr().out
    assert "planner" in out
    assert "done" in out
    assert "executor" not in out    # filtered


@pytest.mark.asyncio
async def test_watcher_errors_on_bad_port(capsys):
    rc = await run_watcher(port=1, role=None)   # unreachable port
    assert rc == 1
    assert "cannot connect" in capsys.readouterr().out
