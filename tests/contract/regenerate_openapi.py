"""Regenerate docs/openapi.json after an intentional API change.

Usage:
    python -m tests.contract.regenerate_openapi > docs/openapi.json
"""

from __future__ import annotations

import json
import sys

from dualai.api.app import create_app
from dualai.api.dependencies import AgentBundle
from dualai.schemas.task import Task


def _null_builder(task: Task) -> AgentBundle:
    raise AssertionError("builder must not be invoked during schema generation")


if __name__ == "__main__":
    app = create_app(builder=_null_builder)
    sys.stdout.write(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n")
