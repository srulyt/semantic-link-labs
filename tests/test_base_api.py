import sys
from types import SimpleNamespace

import pytest

import sempy_labs._authentication as auth
import sempy_labs._helper_functions as helper_functions


class _FakeClient:
    instances = []

    def __init__(self, credential):
        self.credential = credential
        _FakeClient.instances.append(self)

    def get(self, request, **kwargs):
        return SimpleNamespace(status_code=200, request=request)


@pytest.fixture
def fake_client(monkeypatch):
    _FakeClient.instances = []
    monkeypatch.setattr(helper_functions.fabric, "FabricRestClient", _FakeClient)
    return _FakeClient


def test_base_api_with_token_provider_does_not_import_notebookutils(
    monkeypatch, fake_client
):
    # Setting the module to None makes any 'import notebookutils' raise ImportError.
    monkeypatch.setitem(sys.modules, "notebookutils", None)
    credential = object()
    reset_token = auth.token_provider.set(credential)
    try:
        response = helper_functions._base_api(request="/v1/items", client="fabric_sp")
    finally:
        auth.token_provider.reset(reset_token)

    assert response.request == "/v1/items"
    assert fake_client.instances[0].credential is credential


def test_base_api_default_credential_uses_notebookutils_lazily(
    monkeypatch, fake_client
):
    requested = []
    fake_notebookutils = SimpleNamespace(
        credentials=SimpleNamespace(
            getToken=lambda audience: requested.append(audience) or "token"
        )
    )
    monkeypatch.setitem(sys.modules, "notebookutils", fake_notebookutils)

    helper_functions._base_api(request="/v1/items")

    credential = fake_client.instances[0].credential
    assert isinstance(credential, helper_functions.TokenCredential)
    assert requested == []

    monkeypatch.setitem(
        sys.modules,
        "sempy.fabric._credentials",
        SimpleNamespace(build_access_token=lambda token: f"built:{token}"),
    )
    assert credential.get_token("scope") == "built:token"
    assert requested == ["pbi"]
