from __future__ import annotations

import argparse
import asyncio
import json
import sys

from dotenv import load_dotenv

from dualai.agents.loop import run_loop
from dualai.app_factory import _production_builder
from dualai.observability.logger import configure_logging
from dualai.schemas.task import Task


async def _run(goal: str) -> int:
    configure_logging()
    task = Task(goal=goal)
    bundle = _production_builder(task)
    result = await run_loop(
        task=task,
        browser=bundle.browser,
        planner=bundle.planner,
        executor=bundle.executor,
        domain_allowlist=bundle.domain_allowlist,
    )
    print(
        json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False)
    )
    return 0 if result.status == "done" else 1


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="dualai")
    parser.add_argument("goal", help="natural-language task goal")
    args = parser.parse_args(argv)
    return asyncio.run(_run(args.goal))


if __name__ == "__main__":
    sys.exit(main())
