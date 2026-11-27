from types import SimpleNamespace

import pytest

import sempy_labs._list_functions as list_functions

WORKSPACE_ID = "cfafbeb1-8037-4d0c-896e-a46fb27ff229"
ITEM_ID = "5b218778-e7a5-4d73-8187-f10824047715"


@pytest.fixture
def mocked(monkeypatch):
    calls = {"api": [], "resolve": []}

    def fake_base_api(**kwargs):
        calls["api"].append(kwargs)
        return SimpleNamespace(json=lambda: {"id": ITEM_ID})

    def fake_resolve_item_name_and_id(item, type, workspace):
        calls["resolve"].append({"item": item, "type": type, "workspace": workspace})
        return "My Model", ITEM_ID

    monkeypatch.setattr(list_functions, "_base_api", fake_base_api)
    monkeypatch.setattr(
        list_functions,
        "resolve_workspace_name_and_id",
        lambda workspace: ("WS", WORKSPACE_ID),
    )
    monkeypatch.setattr(
        list_functions, "resolve_item_name_and_id", fake_resolve_item_name_and_id
    )
    return calls


def test_update_item_description_only_by_id(mocked):
    result = list_functions.update_item(
        item_type="semantic model",
        current_name=ITEM_ID,
        description="New description",
    )

    assert mocked["resolve"][0]["item"] == ITEM_ID
    assert mocked["resolve"][0]["type"] == "SemanticModel"
    api = mocked["api"][0]
    assert api["request"] == f"/v1/workspaces/{WORKSPACE_ID}/items/{ITEM_ID}"
    assert api["method"] == "patch"
    assert api["payload"] == {"description": "New description"}
    assert result == {"id": ITEM_ID}


def test_update_item_rename_keeps_legacy_positional_call(mocked):
    list_functions.update_item("Lakehouse", "Old", "New")

    assert mocked["resolve"][0]["type"] == "Lakehouse"
    assert mocked["api"][0]["payload"] == {"displayName": "New"}


def test_update_item_requires_a_change(mocked):
    with pytest.raises(ValueError):
        list_functions.update_item("Lakehouse", "Old")

    assert mocked["api"] == []
