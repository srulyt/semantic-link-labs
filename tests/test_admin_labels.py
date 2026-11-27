from types import SimpleNamespace

import pandas as pd

import sempy_labs.admin._labels as labels

LABEL_ID = "fe472f5e-636e-4c10-a1c6-7e9edc0b542d"
ITEM_ID_1 = "fe472f5e-636e-4c10-a1c6-7e9edc0b542a"
ITEM_ID_2 = "fe472f5e-636e-4c10-a1c6-7e9edc0b542c"
WORKSPACE_ID = "e8de1852-7382-480a-8404-d5b1f5e1ab65"

STATUS_RESPONSE = {
    "itemsChangeLabelStatus": [
        {"id": ITEM_ID_1, "type": "Report", "status": "Succeeded"},
        {"id": ITEM_ID_2, "type": "SemanticModel", "status": "InsufficientUsageRights"},
    ]
}


def _mock_base_api(monkeypatch):
    calls = []

    def fake_base_api(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(json=lambda: STATUS_RESPONSE)

    monkeypatch.setattr(labels, "_base_api", fake_base_api)
    return calls


def _fail_list_items():
    raise AssertionError("list_items should not be called when all items are IDs")


def test_bulk_set_labels_accepts_id_and_legacy_item_keys(monkeypatch):
    calls = _mock_base_api(monkeypatch)
    monkeypatch.setattr(labels, "list_items", _fail_list_items)

    df = labels.bulk_set_labels(
        items=[
            {"id": ITEM_ID_1, "type": "Report"},
            {"item": ITEM_ID_2, "type": "SemanticModel"},
        ],
        label_id=LABEL_ID,
    )

    assert calls[0]["request"] == "/v1/admin/items/bulkSetLabels"
    assert calls[0]["payload"] == {
        "items": [
            {"id": ITEM_ID_1, "type": "Report"},
            {"id": ITEM_ID_2, "type": "SemanticModel"},
        ],
        "labelId": LABEL_ID,
        "assignmentMethod": "Standard",
    }
    assert df.to_dict("records") == [
        {"Item Id": ITEM_ID_1, "Item Type": "Report", "Status": "Succeeded"},
        {
            "Item Id": ITEM_ID_2,
            "Item Type": "SemanticModel",
            "Status": "InsufficientUsageRights",
        },
    ]


def test_bulk_set_labels_resolves_item_names(monkeypatch):
    calls = _mock_base_api(monkeypatch)
    monkeypatch.setattr(
        labels,
        "list_items",
        lambda: pd.DataFrame(
            {
                "Item Name": ["Sales Report"],
                "Type": ["Report"],
                "Workspace Id": [WORKSPACE_ID],
                "Item Id": [ITEM_ID_1],
            }
        ),
    )
    monkeypatch.setattr(
        labels,
        "_resolve_workspace_name_and_id",
        lambda workspace: ("Sales", WORKSPACE_ID),
    )

    labels.bulk_set_labels(
        items=[{"id": "Sales Report", "type": "Report", "workspace": "Sales"}],
        label_id=LABEL_ID,
    )

    assert calls[0]["payload"]["items"] == [{"id": ITEM_ID_1, "type": "Report"}]


def test_bulk_remove_labels_returns_statuses(monkeypatch):
    calls = _mock_base_api(monkeypatch)
    monkeypatch.setattr(labels, "list_items", _fail_list_items)

    df = labels.bulk_remove_labels(items=[{"id": ITEM_ID_1, "type": "Report"}])

    assert calls[0]["request"] == "/v1/admin/items/bulkRemoveLabels"
    assert df["Status"].tolist() == ["Succeeded", "InsufficientUsageRights"]
