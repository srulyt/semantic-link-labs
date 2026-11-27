from types import SimpleNamespace

import sempy_labs.connection._items as connection_items

CONNECTION_ID = "f6a39b76-9816-4e4b-b93a-f42e405017b7"

CONNECTION = {
    "id": CONNECTION_ID,
    "displayName": "ContosoConnection",
    "gatewayId": "58376c10-5f61-4024-887e-748df4beae45",
    "connectivityType": "OnPremisesGateway",
    "connectionDetails": {"type": "SQL", "path": "contoso.database.windows.net;sales"},
    "privacyLevel": "Organizational",
    "credentialDetails": {
        "credentialType": "Basic",
        "singleSignOnType": "None",
        "connectionEncryption": "NotEncrypted",
        "skipTestConnection": False,
    },
}


def _mock_base_api(monkeypatch):
    calls = []

    def fake_base_api(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(json=lambda: CONNECTION)

    monkeypatch.setattr(connection_items, "_base_api", fake_base_api)
    return calls


def test_get_connection_returns_single_row_dataframe(monkeypatch):
    calls = _mock_base_api(monkeypatch)

    df = connection_items.get_connection(CONNECTION_ID)

    assert calls[0]["request"] == f"/v1/connections/{CONNECTION_ID}"
    assert list(df.columns) == list(connection_items._CONNECTION_COLUMNS)
    row = df.iloc[0]
    assert row["Connection Name"] == "ContosoConnection"
    assert row["Connection Type"] == "SQL"
    assert row["Credential Type"] == "Basic"
    assert bool(row["Skip Test Connection"]) is False


def test_get_connection_by_name_returns_raw_json(monkeypatch):
    calls = _mock_base_api(monkeypatch)
    monkeypatch.setattr(
        connection_items, "resolve_connection_id", lambda connection: CONNECTION_ID
    )

    result = connection_items.get_connection(
        "ContosoConnection", return_dataframe=False
    )

    assert calls[0]["request"] == f"/v1/connections/{CONNECTION_ID}"
    assert result == CONNECTION
