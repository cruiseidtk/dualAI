"""Contract test: FastAPI OpenAPI schema must match committed baseline.

If the schema diff is intentional (new route / field / status code), regenerate:

    python -m tests.contract.regenerate_openapi > docs/openapi.json

Then review the diff before committing — that diff IS the contract change.
"""
from __future__ import annotations

import json
from pathlib import Path

from dualai.api.app import create_app

from tests.contract.regenerate_openapi import _null_builder

BASELINE = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"


def test_openapi_schema_matches_baseline() -> None:
    assert BASELINE.exists(), (
        f"Missing baseline at {BASELINE}. Generate it first:\n"
        "  python -m tests.contract.regenerate_openapi > docs/openapi.json"
    )
    app = create_app(builder=_null_builder)
    actual = app.openapi()
    expected = json.loads(BASELINE.read_text())

    # sort_keys in regenerate_openapi produces canonical form; normalize `actual` the same way
    actual_canonical = json.loads(json.dumps(actual, sort_keys=True))

    assert actual_canonical == expected, (
        "OpenAPI schema diverges from docs/openapi.json.\n"
        "If intentional: python -m tests.contract.regenerate_openapi > docs/openapi.json\n"
        "If unintentional: revert the API change."
    )
