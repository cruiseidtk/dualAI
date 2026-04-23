from __future__ import annotations
import os
from pathlib import Path

STORAGE_STATE_PATH = Path("storage_state.json")


def github_pat() -> str | None:
    return os.environ.get("GITHUB_PAT")


def storage_state_path() -> Path | None:
    return STORAGE_STATE_PATH if STORAGE_STATE_PATH.exists() else None
