import os

import pytest

REQUIRED = ("E2E_GITHUB_PAT", "E2E_TARGET_REPO", "ANTHROPIC_API_KEY")


@pytest.fixture(scope="session")
def e2e_env():
    missing = [k for k in REQUIRED if not os.environ.get(k)]
    if missing:
        pytest.skip(f"missing env: {', '.join(missing)}")
    return {
        "pat": os.environ["E2E_GITHUB_PAT"],
        "repo": os.environ["E2E_TARGET_REPO"],
    }
