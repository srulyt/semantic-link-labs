import base64
import json
from types import SimpleNamespace

import sempy_labs.mirrored_database._items as md_items
import sempy_labs.mirrored_database._mirroring as md_mirroring

WORKSPACE_ID = "a0a0a0a0-bbbb-cccc-dddd-e1e1e1e1e1e1"
ITEM_ID = "b1b1b1b1-cccc-dddd-eeee-f2f2f2f2f2f2"

MIRRORING_JSON = {
    "properties": {
        "source": {
            "type": "AzureSqlDatabase",
            "typeProperties": {"connection": "c0c0c0c0-0000-0000-0000-000000000000"},
        },
        "target": {
            "type": "MountedRelationalDatabase",
            "typeProperties": {"defaultSchema": "dbo", "format": "Delta"},
        },
    }
}


def _mock_base_api(monkeypatch, module, response=None):
    calls = []

    def fake_base_api(**kwargs):
        calls.append(kwargs)
        return response

    monkeypatch.setattr(module, "_base_api", fake_base_api)
    return calls


def _decode_part(part):
    return json.loads(base64.b64decode(part["payload"]).decode("utf-8"))


def test_create_mirrored_database_with_definition_returns_id(monkeypatch):
    monkeypatch.setattr(
        md_items,
        "resolve_workspace_name_and_id",
        lambda workspace: ("WS", WORKSPACE_ID),
    )
    calls = _mock_base_api(monkeypatch, md_items, response={"id": ITEM_ID})

    result = md_items.create_mirrored_database(
        "Mirror 1", description="desc", definition=MIRRORING_JSON
    )

    assert result == ITEM_ID
    call = calls[0]
    assert call["request"] == f"/v1/workspaces/{WORKSPACE_ID}/mirroredDatabases"
    assert call["lro_return_json"] is True
    assert call["payload"]["displayName"] == "Mirror 1"
    assert call["payload"]["description"] == "desc"
    parts = call["payload"]["definition"]["parts"]
    assert parts[0]["path"] == "mirroring.json"
    assert parts[0]["payloadType"] == "InlineBase64"
    assert _decode_part(parts[0]) == MIRRORING_JSON


def test_update_mirrored_database_definition_payload(monkeypatch):
    monkeypatch.setattr(
        md_items,
        "resolve_workspace_name_and_id",
        lambda workspace: ("WS", WORKSPACE_ID),
    )
    monkeypatch.setattr(
        md_items,
        "resolve_item_name_and_id",
        lambda item, type, workspace: ("Mirror 1", ITEM_ID),
    )
    calls = _mock_base_api(monkeypatch, md_items, response=200)

    md_items.update_mirrored_database_definition("Mirror 1", MIRRORING_JSON)

    call = calls[0]
    assert (
        call["request"]
        == f"/v1/workspaces/{WORKSPACE_ID}/mirroredDatabases/{ITEM_ID}/updateDefinition"
    )
    assert "json" not in call
    assert set(call["payload"]) == {"definition"}
    definition = call["payload"]["definition"]
    assert "format" not in definition
    assert definition["parts"][0]["path"] == "mirroring.json"
    assert _decode_part(definition["parts"][0]) == MIRRORING_JSON


def test_update_mirrored_database_definition_accepts_parts(monkeypatch):
    monkeypatch.setattr(
        md_items,
        "resolve_workspace_name_and_id",
        lambda workspace: ("WS", WORKSPACE_ID),
    )
    monkeypatch.setattr(
        md_items,
        "resolve_item_name_and_id",
        lambda item, type, workspace: ("Mirror 1", ITEM_ID),
    )
    calls = _mock_base_api(monkeypatch, md_items, response=200)
    definition = {
        "parts": [
            {"path": "mirroring.json", "payload": "e30=", "payloadType": "InlineBase64"}
        ]
    }

    md_items.update_mirrored_database_definition(ITEM_ID, definition)

    assert calls[0]["payload"] == {"definition": definition}


def _patch_mirroring_resolution(monkeypatch):
    monkeypatch.setattr(md_mirroring, "resolve_workspace_id", lambda w: WORKSPACE_ID)
    monkeypatch.setattr(
        md_mirroring, "resolve_item_id", lambda item, type, workspace: ITEM_ID
    )


def test_get_mirroring_status_default_returns_status_only(monkeypatch, capsys):
    _patch_mirroring_resolution(monkeypatch)
    error = {"errorCode": "SourceUnreachable", "message": "Boom"}
    _mock_base_api(
        monkeypatch,
        md_mirroring,
        response=SimpleNamespace(json=lambda: {"status": "Running", "error": error}),
    )

    assert md_mirroring.get_mirroring_status(ITEM_ID) == "Running"
    assert "SourceUnreachable" in capsys.readouterr().out


def test_get_mirroring_status_return_error(monkeypatch):
    _patch_mirroring_resolution(monkeypatch)
    error = {"errorCode": "SourceUnreachable", "message": "Boom"}
    _mock_base_api(
        monkeypatch,
        md_mirroring,
        response=SimpleNamespace(json=lambda: {"status": "Running", "error": error}),
    )

    assert md_mirroring.get_mirroring_status(ITEM_ID, return_error=True) == (
        "Running",
        error,
    )


def test_get_mirroring_status_return_error_none(monkeypatch):
    _patch_mirroring_resolution(monkeypatch)
    _mock_base_api(
        monkeypatch,
        md_mirroring,
        response=SimpleNamespace(json=lambda: {"status": "Running"}),
    )

    assert md_mirroring.get_mirroring_status(ITEM_ID, return_error=True) == (
        "Running",
        None,
    )


def test_get_tables_mirroring_status_keeps_missing_error_null(monkeypatch):
    _patch_mirroring_resolution(monkeypatch)
    _mock_base_api(
        monkeypatch,
        md_mirroring,
        response=[
            {
                "data": [
                    {
                        "sourceSchemaName": "dbo",
                        "sourceTableName": "ok",
                        "status": "Replicating",
                        "metrics": {"processedRows": 6},
                    },
                    {
                        "sourceSchemaName": "dbo",
                        "sourceTableName": "bad",
                        "status": "Failed",
                        "error": {"errorCode": "E1", "message": "Failed"},
                    },
                ]
            }
        ],
    )

    df = md_mirroring.get_tables_mirroring_status(ITEM_ID)

    assert df["Error Code"].iloc[0] is None
    assert df["Error Message"].iloc[0] is None
    assert df["Error Code"].iloc[1] == "E1"
    assert df["Processed Rows"].tolist() == [6, 0]
