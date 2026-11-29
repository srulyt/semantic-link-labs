from types import SimpleNamespace

import pandas as pd
import pytest

import sempy_labs.admin._domains as domains

DOMAIN_ID = "9eba6944-daff-4441-b9b5-630ce34238fd"
WORKSPACE_ID_1 = "e8de1852-7382-480a-8404-d5b1f5e1ab65"
WORKSPACE_ID_2 = "5348d3a9-c096-4074-9083-09e3ca69c8e5"


def _mock_base_api(monkeypatch, response=None):
    calls = []

    def fake_base_api(**kwargs):
        calls.append(kwargs)
        return response

    monkeypatch.setattr(domains, "_base_api", fake_base_api)
    return calls


def test_create_domain_returns_domain_id(monkeypatch):
    calls = _mock_base_api(
        monkeypatch,
        response=SimpleNamespace(
            json=lambda: {"id": DOMAIN_ID, "displayName": "Finance"}
        ),
    )

    result = domains.create_domain("Finance", description="Finance data")

    assert result == DOMAIN_ID
    assert calls[0]["request"] == "/v1/admin/domains"
    assert calls[0]["payload"] == {
        "displayName": "Finance",
        "description": "Finance data",
    }


def test_unassign_domain_workspaces_accepts_ids_without_listing(monkeypatch):
    calls = _mock_base_api(monkeypatch)
    monkeypatch.setattr(domains, "resolve_domain_id", lambda domain: DOMAIN_ID)

    def fail_list_workspaces(*_args, **_kwargs):
        raise AssertionError("list_workspaces should not be called for IDs")

    monkeypatch.setattr(domains, "list_workspaces", fail_list_workspaces)

    domains.unassign_domain_workspaces("Finance", [WORKSPACE_ID_1, WORKSPACE_ID_2])

    assert calls[0]["request"] == f"/v1/admin/domains/{DOMAIN_ID}/unassignWorkspaces"
    assert calls[0]["payload"] == {"workspacesIds": [WORKSPACE_ID_1, WORKSPACE_ID_2]}


def test_unassign_domain_workspaces_mixed_names_and_legacy_keyword(monkeypatch):
    calls = _mock_base_api(monkeypatch)
    monkeypatch.setattr(domains, "resolve_domain_id", lambda domain: DOMAIN_ID)
    monkeypatch.setattr(
        domains,
        "list_workspaces",
        lambda: pd.DataFrame({"Name": ["Sales"], "Id": [WORKSPACE_ID_2]}),
    )

    domains.unassign_domain_workspaces(
        "Finance", workspace_names=[WORKSPACE_ID_1, "Sales"]
    )

    assert calls[0]["payload"] == {"workspacesIds": [WORKSPACE_ID_1, WORKSPACE_ID_2]}


def test_unassign_domain_workspaces_rejects_unknown_name(monkeypatch):
    calls = _mock_base_api(monkeypatch)
    monkeypatch.setattr(domains, "resolve_domain_id", lambda domain: DOMAIN_ID)
    monkeypatch.setattr(
        domains,
        "list_workspaces",
        lambda: pd.DataFrame({"Name": ["Sales"], "Id": [WORKSPACE_ID_2]}),
    )

    with pytest.raises(ValueError):
        domains.unassign_domain_workspaces("Finance", "Missing")

    assert calls == []


LABEL_ID = "95c04e91-79d3-4287-b282-dbd62e11f566"


def test_list_domains_includes_default_label_id(monkeypatch):
    _mock_base_api(
        monkeypatch,
        response=SimpleNamespace(
            json=lambda: {
                "domains": [
                    {
                        "id": DOMAIN_ID,
                        "displayName": "Finance",
                        "defaultLabelId": LABEL_ID,
                    },
                    {"id": WORKSPACE_ID_1, "displayName": "HR"},
                ]
            }
        ),
    )

    df = domains.list_domains()

    assert df["Default Label Id"].tolist() == [LABEL_ID, None]


def test_update_domain_description_only(monkeypatch):
    calls = _mock_base_api(
        monkeypatch,
        response=SimpleNamespace(
            json=lambda: {"id": DOMAIN_ID, "displayName": "Finance"}
        ),
    )
    monkeypatch.setattr(domains, "resolve_domain_id", lambda domain: DOMAIN_ID)

    result = domains.update_domain("Finance", description="New description")

    assert calls[0]["request"] == f"/v1/admin/domains/{DOMAIN_ID}"
    assert calls[0]["method"] == "patch"
    assert calls[0]["payload"] == {"description": "New description"}
    assert result["displayName"] == "Finance"


def test_update_domain_ignores_contributors_scope(monkeypatch, capsys):
    calls = _mock_base_api(
        monkeypatch, response=SimpleNamespace(json=lambda: {"id": DOMAIN_ID})
    )
    monkeypatch.setattr(domains, "resolve_domain_id", lambda domain: DOMAIN_ID)

    domains.update_domain(DOMAIN_ID, description="d", contributors_scope="AdminsOnly")

    # The live API rejects any body containing contributorsScope with 400 "Invalid Request Body".
    assert calls[0]["payload"] == {"description": "d"}
    assert "deprecated and ignored" in capsys.readouterr().out


@pytest.mark.parametrize("kwargs", [{}, {"contributors_scope": "AdminsOnly"}])
def test_update_domain_requires_description(monkeypatch, kwargs):
    calls = _mock_base_api(monkeypatch)
    monkeypatch.setattr(domains, "resolve_domain_id", lambda domain: DOMAIN_ID)

    with pytest.raises(ValueError):
        domains.update_domain("Finance", **kwargs)

    assert calls == []
