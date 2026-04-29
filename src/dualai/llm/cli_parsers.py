"""Utilities shared by all CLI-backed LLM clients.

CLI tools return free-form text; these helpers pull out the JSON object
we asked for (tolerating markdown fences) and estimate token counts."""

from __future__ import annotations

import re


def estimate_tokens(text: str) -> int:
    """Rough token count — CLI backends rarely report real usage.
    4 chars/token is the well-known heuristic for English; close enough."""
    return max(1, len(text) // 4)


def extract_json_block(text: str) -> str:
    """Find the first JSON object in `text`.

    Tolerant of:
      - markdown fences:  ```json\n{…}\n```
      - prose prefix:     "Here's the JSON:\n{…}"
      - trailing text:    "{…}\n\nLet me know if…"
    """
    if not text.strip():
        raise ValueError("empty response")

    # 1. Markdown fenced block (```json … ``` or ``` … ```)
    fence = re.search(r"```(?:json)?\s*\n(.*?)\n```", text, re.DOTALL)
    if fence:
        return fence.group(1).strip()

    # 2. Braced region — scan for balanced {}
    start = text.find("{")
    if start == -1:
        raise ValueError(f"no '{{' found in response: {text[:200]!r}")
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if escape:
            escape = False
            continue
        if ch == "\\" and in_str:
            escape = True
            continue
        if ch == '"' and not escape:
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    raise ValueError("unbalanced braces in JSON candidate")
