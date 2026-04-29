from __future__ import annotations

from typing import Any

from dualai.schemas.observation import Interactable

ARIA_INTERACTABLE_ROLES: frozenset[str] = frozenset(
    {
        "button",
        "link",
        "textbox",
        "searchbox",
        "combobox",
        "checkbox",
        "radio",
        "switch",
        "menuitem",
        "tab",
        "option",
    }
)


def build_index(
    tree: dict[str, Any] | None,
) -> tuple[list[Interactable], list[dict[str, Any]]]:
    """Walk a Playwright accessibility snapshot; collect interactable nodes."""
    interactables: list[Interactable] = []
    raw_nodes: list[dict[str, Any]] = []
    if tree is None:
        return interactables, raw_nodes

    def walk(node: dict[str, Any]) -> None:
        role = node.get("role", "")
        if role in ARIA_INTERACTABLE_ROLES:
            idx = len(interactables)
            interactables.append(
                Interactable(
                    index=idx,
                    role=role,
                    name=node.get("name", "") or "",
                    value=node.get("value"),
                )
            )
            raw_nodes.append(node)
        for child in node.get("children", []) or []:
            walk(child)

    walk(tree)
    return interactables, raw_nodes
