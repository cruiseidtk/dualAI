from dualai.browser.indexer import ARIA_INTERACTABLE_ROLES, build_index


def test_extracts_interactable_roles_in_order():
    tree = {
        "role": "WebArea",
        "name": "page",
        "children": [
            {"role": "link", "name": "Home"},
            {"role": "textbox", "name": "Title", "value": ""},
            {"role": "button", "name": "Submit"},
            {"role": "text", "name": "junk"},
            {"role": "checkbox", "name": "Public"},
        ],
    }
    interactables, raw_nodes = build_index(tree)
    assert [i.role for i in interactables] == ["link", "textbox", "button", "checkbox"]
    assert [i.index for i in interactables] == [0, 1, 2, 3]
    assert interactables[1].name == "Title"
    assert len(raw_nodes) == 4


def test_recurses_into_children():
    tree = {
        "role": "WebArea",
        "name": "",
        "children": [
            {
                "role": "group",
                "name": "form",
                "children": [
                    {"role": "button", "name": "Inner"},
                ],
            },
        ],
    }
    interactables, _ = build_index(tree)
    assert len(interactables) == 1
    assert interactables[0].name == "Inner"


def test_interactable_roles_constant_stable():
    assert "button" in ARIA_INTERACTABLE_ROLES
    assert "textbox" in ARIA_INTERACTABLE_ROLES
    assert "link" in ARIA_INTERACTABLE_ROLES
    assert "checkbox" in ARIA_INTERACTABLE_ROLES
    assert "combobox" in ARIA_INTERACTABLE_ROLES
