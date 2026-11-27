from types import SimpleNamespace

import pandas as pd
import pytest

import sempy_labs._tags as tags
import sempy_labs.admin._tags as admin_tags

DOMAIN_ID = "e408a2ca-0e43-49d6-86d3-f2558508d32a"
TAG_ID_1 = "e281785b-5608-41ac-a1a1-78b48b95b825"
TAG_ID_2 = "24402490-9519-48b9-9d51-b2db4095a56b"


def _response(body):
    return SimpleNamespace(json=lambda: body)


def _mock_base_api(monkeypatch, module, response=None):
    calls = []

    def fake_base_api(**kwargs):
        calls.append(kwargs)
        return response

    monkeypatch.setattr(module, "_base_api", fake_base_api)
    return calls


def _existing_tags(rows=None):
    return pd.DataFrame(
        rows or [], columns=["Tag Name", "Tag Id", "Scope Type", "Domain Id"]
    )


def test_list_tags_includes_scope(monkeypatch):
    _mock_base_api(
        monkeypatch,
        tags,
        response=[
            {
                "value": [
                    {"id": TAG_ID_1, "displayName": "A", "scope": {"type": "Tenant"}},
                    {
                        "id": TAG_ID_2,
                        "displayName": "B",
                        "scope": {"type": "Domain", "domainId": DOMAIN_ID},
                    },
                ]
            }
        ],
    )

    df = tags.list_tags()

    assert df["Scope Type"].tolist() == ["Tenant", "Domain"]
    assert df["Domain Id"].iloc[0] is None
    assert df["Domain Id"].iloc[1] == DOMAIN_ID


def test_create_tags_uses_documented_path_and_returns_created_tags(monkeypatch):
    monkeypatch.setattr(admin_tags, "list_tags", lambda: _existing_tags())
    calls = _mock_base_api(
        monkeypatch,
        admin_tags,
        response=_response(
            {
                "tags": [
                    {"id": TAG_ID_1, "displayName": "A", "scope": {"type": "Tenant"}},
                    {"id": TAG_ID_2, "displayName": "B", "scope": {"type": "Tenant"}},
                ]
            }
        ),
    )

    df = admin_tags.create_tags(["A", "B"])

    assert len(calls) == 1
    assert calls[0]["request"] == "/v1/admin/tags/bulkCreateTags"
    assert calls[0]["method"] == "post"
    assert calls[0]["payload"] == {
        "createTagsRequest": [{"displayName": "A"}, {"displayName": "B"}]
    }
    assert df["Tag Id"].tolist() == [TAG_ID_1, TAG_ID_2]
    assert df["Scope Type"].tolist() == ["Tenant", "Tenant"]


def test_create_tags_domain_scope(monkeypatch):
    import sempy_labs.admin._domains as domains

    monkeypatch.setattr(domains, "resolve_domain_id", lambda domain: DOMAIN_ID)
    # A tenant tag with the same name must not block creating the domain tag.
    monkeypatch.setattr(
        admin_tags,
        "list_tags",
        lambda: _existing_tags([["A", TAG_ID_2, "Tenant", None]]),
    )
    calls = _mock_base_api(
        monkeypatch,
        admin_tags,
        response=_response(
            {
                "tags": [
                    {
                        "id": TAG_ID_1,
                        "displayName": "A",
                        "scope": {"type": "Domain", "domainId": DOMAIN_ID},
                    }
                ]
            }
        ),
    )

    df = admin_tags.create_tags("A", scope="Domain", domain="Finance")

    assert calls[0]["payload"] == {
        "createTagsRequest": [{"displayName": "A"}],
        "scope": {"type": "Domain", "domainId": DOMAIN_ID},
    }
    assert df["Domain Id"].tolist() == [DOMAIN_ID]


def test_create_tags_domain_scope_requires_domain(monkeypatch):
    calls = _mock_base_api(monkeypatch, admin_tags)

    with pytest.raises(ValueError):
        admin_tags.create_tags("A", scope="Domain")

    assert calls == []


def test_create_tags_skips_existing_and_returns_empty(monkeypatch):
    monkeypatch.setattr(
        admin_tags,
        "list_tags",
        lambda: _existing_tags([["A", TAG_ID_1, "Tenant", None]]),
    )
    calls = _mock_base_api(monkeypatch, admin_tags)

    df = admin_tags.create_tags("A")

    assert calls == []
    assert df.empty
    assert "Tag Id" in df.columns


def test_resolve_tag_id_filters_by_name(monkeypatch):
    monkeypatch.setattr(
        admin_tags,
        "list_tags",
        lambda: _existing_tags(
            [["A", TAG_ID_1, "Tenant", None], ["B", TAG_ID_2, "Tenant", None]]
        ),
    )

    assert admin_tags.resolve_tag_id("B") == TAG_ID_2
    with pytest.raises(ValueError):
        admin_tags.resolve_tag_id("Missing")
