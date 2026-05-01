"""Emit Pydantic-serialized golden bytes for every wire message type.

Run:

    uv run python -m tests.crossruntime.generate_python_goldens

Writes:

    internal/protocol/testdata/python_planner_messages.jsonl
    internal/protocol/testdata/python_executor_messages.jsonl

These golden files are checked in. The Go cross-runtime test
(`internal/protocol/crossruntime_test.go`) reads them and asserts the Go
decoders accept every line. Re-run this script whenever a Pydantic
schema changes.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running from repo root without `pip install -e .`.
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from dualai.schemas.action import Bash, Click, Goto  # noqa: E402
from dualai.schemas.action import ActionResult  # noqa: E402
from dualai.schemas.control import (  # noqa: E402
    ApprovalDecision,
    ApprovalRequest,
    End,
    ExecutorFault,
    NextGoal,
    Start,
    StepReport,
)
from dualai.schemas.observation import (  # noqa: E402
    Interactable,
    Observation,
    ToolOutput,
    WtermError,
    WtermErrorType,
)
from dualai.schemas.planner import PlannerResult  # noqa: E402

OUT_DIR = ROOT / "internal" / "protocol" / "testdata"


def planner_messages() -> list[object]:
    return [
        Start(goal="summarise README.md", start_url="https://example.com"),
        Start(goal="pure-shell task"),  # start_url omitted
        NextGoal(step=0, next_goal="open the issues page"),
        ApprovalDecision(step=2, approved=True),
        ApprovalDecision(step=2, approved=False, reason="denied by user"),
        End(status="done", result=PlannerResult(summary="all good")),
        End(status="aborted", reason="max_steps"),
    ]


def executor_messages() -> list[object]:
    obs_empty = Observation(step=0, url="", title="(browser not yet started)")
    obs_full = Observation(
        step=3,
        url="https://example.com/issues",
        title="Issues",
        aria_snapshot="- main\n  - link 'New issue'",
        interactables=[
            Interactable(index=0, role="link", name="New issue"),
            Interactable(index=1, role="textbox", name="Search", value=""),
        ],
        errors=[
            WtermError(
                type=WtermErrorType.selector_not_found,
                message="missing #foo",
                recoverable=True,
            )
        ],
        tool_outputs=[
            ToolOutput(action="bash", ok=True, text="hello\n"),
        ],
    )
    return [
        StepReport(step=0, observation=obs_empty),  # initial step
        StepReport(
            step=1,
            observation=obs_full,
            action=Goto(url="https://example.com/issues"),
            action_result=ActionResult(ok=True, action="goto"),
            executor_tokens_in=42,
            executor_tokens_out=8,
            executor_model="claude-sonnet-4-6",
        ),
        StepReport(
            step=2,
            observation=obs_full,
            action=Click(index=0),
            action_result=ActionResult(ok=False, action="click", error="not found"),
            executor_tokens_in=10,
            executor_tokens_out=4,
            executor_model="claude-sonnet-4-6",
        ),
        ApprovalRequest(
            step=3,
            action=Bash(command="git push origin main", timeout_sec=30),
            reason="pushes changes to a remote repository",
        ),
        ExecutorFault(step=4, error="anthropic 429: rate limited"),
    ]


def write_jsonl(path: Path, messages: list[object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for msg in messages:
        # by_alias=True so Wait("for") serializes as "for", matching Go.
        lines.append(msg.model_dump_json(by_alias=True))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {len(messages)} messages -> {path.relative_to(ROOT)}")


def main() -> None:
    write_jsonl(OUT_DIR / "python_planner_messages.jsonl", planner_messages())
    write_jsonl(OUT_DIR / "python_executor_messages.jsonl", executor_messages())


if __name__ == "__main__":
    main()
