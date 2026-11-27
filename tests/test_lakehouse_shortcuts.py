from types import SimpleNamespace

import pytest

import sempy_labs.lakehouse._shortcuts as shortcuts

WORKSPACE_ID = "cfafbeb1-8037-4d0c-896e-a46fb27ff222"
LAKEHOUSE_ID = "25bac802-080d-4f73-8a42-1b406eb1fceb"
CONNECTION_ID = "91324db9-8dc4-4730-a1e5-bafabf1fb91e"
SHORTCUTS_URL = f"/v1/workspaces/{WORKSPACE_ID}/items/{LAKEHOUSE_ID}/shortcuts"


@pytest.fixture
def calls(monkeypatch):
    calls = []

    def fake_base_api(**kwargs):
        calls.append(kwargs)
        payload = kwargs.get("payload") or {}
        return SimpleNamespace(json=lambda: {**payload, "created": True})

    monkeypatch.setattr(shortcuts, "_base_api", fake_base_api)
    monkeypatch.setattr(
        shortcuts,
        "resolve_workspace_name_and_id",
        lambda workspace: ("WS", WORKSPACE_ID),
    )
    monkeypatch.setattr(
        shortcuts,
        "resolve_lakehouse_name_and_id",
        lambda lakehouse, workspace: ("LH", LAKEHOUSE_ID),
    )
    return calls


def test_create_shortcut_legacy_defaults(calls):
    result = shortcuts.create_shortcut(
        "Partner Products",
        "https://contosoadlsaccount.dfs.core.windows.net",
        "/mycontainer/data/ContosoProducts",
        "adlsGen2",
        CONNECTION_ID,
    )

    call = calls[0]
    assert call["request"] == SHORTCUTS_URL
    assert call["method"] == "post"
    assert call["payload"] == {
        "path": "Tables",
        "name": "PartnerProducts",
        "target": {
            "adlsGen2": {
                "connectionId": CONNECTION_ID,
                "location": "https://contosoadlsaccount.dfs.core.windows.net",
                "subpath": "/mycontainer/data/ContosoProducts",
            }
        },
    }
    assert result["created"] is True


def test_create_shortcut_blob_files_path_with_conflict_policy(calls):
    shortcuts.create_shortcut(
        shortcut_name="My Blob",
        location="https://account.blob.core.windows.net",
        subpath="/tables",
        source="AzureBlobStorage",
        connection_id=CONNECTION_ID,
        path="Files/landing",
        shortcut_conflict_policy="CreateOrOverwrite",
        validate_name=True,
    )

    call = calls[0]
    assert (
        call["request"] == f"{SHORTCUTS_URL}?shortcutConflictPolicy=CreateOrOverwrite"
    )
    assert call["status_codes"] == [200, 201]
    assert call["payload"]["path"] == "Files/landing"
    # validate_name=True keeps the name verbatim (spaces are allowed outside 'Tables').
    assert call["payload"]["name"] == "My Blob"
    assert "azureBlobStorage" in call["payload"]["target"]


def test_create_shortcut_dataverse_target_properties(calls):
    shortcuts.create_shortcut(
        shortcut_name="account",
        source="dataverse",
        connection_id=CONNECTION_ID,
        target_properties={
            "environmentDomain": "https://contoso.crm.dynamics.com",
            "tableName": "account",
            "deltaLakeFolder": "folder",
        },
    )

    assert calls[0]["payload"]["target"] == {
        "dataverse": {
            "connectionId": CONNECTION_ID,
            "environmentDomain": "https://contoso.crm.dynamics.com",
            "tableName": "account",
            "deltaLakeFolder": "folder",
        }
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {"shortcut_name": "My Table", "validate_name": True},
        {"shortcut_name": "a+b", "validate_name": True},
        {"shortcut_name": "x", "source": "unknown"},
        {"shortcut_name": "x", "path": "Other"},
        {"shortcut_name": "x", "shortcut_conflict_policy": "Replace"},
        {"shortcut_name": "x", "location": None},
    ],
)
def test_create_shortcut_rejects_invalid_input(calls, kwargs):
    args = {
        "location": "https://account.dfs.core.windows.net",
        "subpath": "/container",
        "source": "adlsGen2",
        "connection_id": CONNECTION_ID,
    }
    args.update(kwargs)

    with pytest.raises(ValueError):
        shortcuts.create_shortcut(**args)

    assert calls == []


def test_list_shortcuts_maps_blob_and_onelake_targets(monkeypatch):
    monkeypatch.setattr(
        shortcuts, "resolve_workspace_id", lambda workspace: WORKSPACE_ID
    )
    monkeypatch.setattr(
        shortcuts,
        "resolve_lakehouse_name_and_id",
        lambda lakehouse, workspace: ("LH", LAKEHOUSE_ID),
    )
    monkeypatch.setattr(
        shortcuts, "resolve_workspace_name", lambda workspace_id, throw_error: "WS"
    )
    monkeypatch.setattr(
        shortcuts.fabric, "list_items", lambda workspace: shortcuts.pd.DataFrame()
    )

    def fake_base_api(**kwargs):
        return [
            {
                "value": [
                    {
                        "name": "blob",
                        "path": "Files",
                        "target": {
                            "type": "AzureBlobStorage",
                            "azureBlobStorage": {
                                "location": "https://account.blob.core.windows.net",
                                "subpath": "/tables",
                                "connectionId": CONNECTION_ID,
                            },
                        },
                    },
                    {
                        "name": "lake",
                        "path": "Tables",
                        "target": {
                            "type": "OneLake",
                            "oneLake": {
                                "workspaceId": WORKSPACE_ID,
                                "itemId": LAKEHOUSE_ID,
                                "path": "Tables/sales",
                            },
                        },
                    },
                ]
            }
        ]

    monkeypatch.setattr(shortcuts, "_base_api", fake_base_api)

    df = shortcuts.list_shortcuts()

    blob = df.iloc[0]
    assert blob["Connection Id"] == CONNECTION_ID
    assert blob["Location"] == "https://account.blob.core.windows.net"
    assert blob["SubPath"] == "/tables"
    assert df.iloc[1]["OneLake Path"] == "Tables/sales"
