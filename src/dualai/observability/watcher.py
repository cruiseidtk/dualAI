"""Watcher client — subscribes to an `EventBroadcaster` via TCP loopback
and pretty-prints filtered events."""
from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

DIM = "\033[2m"
RESET = "\033[0m"
CYAN = "\033[36m"
YELLOW = "\033[33m"
GREEN = "\033[32m"
RED = "\033[31m"
MAGENTA = "\033[35m"

ROLE_FILTERS: dict[str | None, set[str] | None] = {
    "planner": {"planner", "done", "aborted"},
    "executor": {
        "executor",
        "executor_recv_start",
        "executor_recv_goal",
        "executor_recv_end",
        "executor_fault",
        "action_result",
        "done",
        "aborted",
    },
    None: None,  # show all
}


def _fmt_planner(e: dict[str, Any]) -> str:
    step = e.get("step", "?")
    thought = (e.get("thought") or "").strip()
    goal = (e.get("next_goal") or "").strip()
    trailer = f"  {DIM}({thought}){RESET}" if thought else ""
    return f"{CYAN}[step {step}]{RESET} {MAGENTA}🧠 planner{RESET}  {goal}{trailer}"


def _fmt_executor(e: dict[str, Any]) -> str:
    step = e.get("step", "?")
    action = e.get("action", {}) or {}
    name = action.get("action", "?")
    pieces = [name]
    for k, v in action.items():
        if k == "action":
            continue
        pieces.append(f"{k}={v!r}")
    return f"{CYAN}[step {step}]{RESET} {YELLOW}🖱  executor{RESET}  {' '.join(pieces)}"


def _fmt_action_result(e: dict[str, Any]) -> str:
    step = e.get("step", "?")
    head = f"{CYAN}[step {step}]{RESET}"
    text = (e.get("text") or "").rstrip("\n")
    extracted = e.get("extracted")
    truncated = e.get("truncated")
    if e.get("ok"):
        suffix_parts: list[str] = []
        if text:
            preview = text if len(text) <= 800 else text[:800] + "…"
            indented = "\n".join("    " + ln for ln in preview.splitlines())
            suffix_parts.append("\n" + indented)
        if extracted:
            suffix_parts.append(f"  extracted={extracted!r}")
        if truncated:
            suffix_parts.append(f"  {DIM}(truncated){RESET}")
        suffix = "".join(suffix_parts)
        return f"{head} {DIM}   → ok{RESET}{suffix}"
    err = e.get("error", "")
    body = f"{head} {RED}   → fail{RESET}  {err}"
    if text:
        indented = "\n".join("    " + ln for ln in text.splitlines())
        body += "\n" + indented
    return body


def _fmt_end(e: dict[str, Any]) -> str:
    if e.get("type") == "done":
        return f"{GREEN}══ done{RESET}  {e.get('result') or ''}"
    return f"{RED}══ aborted: {e.get('reason', '?')}{RESET}"


def _fmt_executor_recv_start(e: dict[str, Any]) -> str:
    goal = (e.get("goal") or "").strip()
    url = e.get("start_url")
    suffix = f"  {DIM}url={url}{RESET}" if url else ""
    return f"{CYAN}[step 0]{RESET} {YELLOW}▶  start{RESET}  {goal}{suffix}"


def _fmt_executor_recv_goal(e: dict[str, Any]) -> str:
    step = e.get("step", "?")
    goal = (e.get("next_goal") or "").strip()
    return (
        f"{CYAN}[step {step}]{RESET} {YELLOW}◀  recv next_goal{RESET}  {goal}"
    )


def _fmt_executor_recv_end(e: dict[str, Any]) -> str:
    step = e.get("step", "?")
    status = e.get("status") or e.get("reason") or ""
    suffix = f"  {DIM}({status}){RESET}" if status else ""
    return f"{CYAN}[step {step}]{RESET} {YELLOW}■  end{RESET}{suffix}"


def _fmt_executor_fault(e: dict[str, Any]) -> str:
    step = e.get("step", "?")
    err = e.get("error", "")
    return f"{CYAN}[step {step}]{RESET} {RED}✗  executor fault{RESET}  {err}"


def render(event: dict[str, Any]) -> str | None:
    """Return a formatted line for the given event, or None to skip."""
    t = event.get("type")
    if t == "planner":
        return _fmt_planner(event)
    if t == "executor":
        return _fmt_executor(event)
    if t == "action_result":
        return _fmt_action_result(event)
    if t == "executor_recv_start":
        return _fmt_executor_recv_start(event)
    if t == "executor_recv_goal":
        return _fmt_executor_recv_goal(event)
    if t == "executor_recv_end":
        return _fmt_executor_recv_end(event)
    if t == "executor_fault":
        return _fmt_executor_fault(event)
    if t in ("done", "aborted"):
        return _fmt_end(event)
    return None


async def run_watcher(
    *, port: int, role: str | None = None, host: str = "127.0.0.1"
) -> int:
    allowed = ROLE_FILTERS.get(role)
    try:
        reader, writer = await asyncio.open_connection(host, port)
    except (ConnectionRefusedError, OSError) as e:
        print(f"{RED}cannot connect to {host}:{port}: {e}{RESET}")
        return 1

    print(
        f"{DIM}watching {host}:{port} role={role or 'all'} — ctrl-C to detach{RESET}"
    )
    try:
        while True:
            raw = await reader.readline()
            if not raw:
                break
            try:
                event = json.loads(raw.decode())
            except json.JSONDecodeError:
                continue
            t = event.get("type", "")
            if allowed is not None and t not in allowed:
                continue
            line = render(event)
            if line is not None:
                print(line, flush=True)
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
    return 0
