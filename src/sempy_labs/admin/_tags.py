from .._helper_functions import (
    _print_status,
    _base_api,
    _create_dataframe,
    _is_valid_uuid,
)
from uuid import UUID
from sempy_labs._tags import list_tags
import sempy_labs._icons as icons
from typing import List, Literal, Optional
import pandas as pd
from sempy._utils._log import log


@log
def resolve_tag_id(tag: str | UUID):

    if _is_valid_uuid(tag):
        tag_id = tag
    else:
        df = list_tags()
        df = df[df["Tag Name"] == tag]
        if df.empty:
            raise ValueError(f"{icons.red_dot} The '{tag}' tag does not exist.")
        tag_id = df.iloc[0]["Tag Id"]

    return tag_id


@log
def create_tags(
    tags: str | List[str],
    scope: Literal["Tenant", "Domain"] = "Tenant",
    domain: Optional[str | UUID] = None,
) -> pd.DataFrame:
    """
    Creates a new tag or tags.

    This is a wrapper function for the following API: `Tags - Bulk Create Tags <https://learn.microsoft.com/rest/api/fabric/admin/tags/bulk-create-tags>`_.

    Service Principal Authentication is supported (see `here <https://github.com/microsoft/semantic-link-labs/blob/main/notebooks/Service%20Principal.ipynb>`_ for examples).

    Parameters
    ----------
    tags : str | typing.List[str]
        The name of the tag or tags to create.
    scope : typing.Literal["Tenant", "Domain"], default="Tenant"
        The scope of the tags. 'Tenant' creates tenant-wide tags; 'Domain' creates tags scoped to the specified domain.
    domain : str | uuid.UUID, default=None
        The domain name or ID. Required when scope is 'Domain'.

    Returns
    -------
    pandas.DataFrame
        A pandas dataframe showing the created tags (with the same columns as :func:`sempy_labs.list_tags`).
        The dataframe is empty if no new tags were created.
    """

    columns = {
        "Tag Name": "string",
        "Tag Id": "string",
        "Scope Type": "string",
        "Domain Id": "string",
    }
    df_created = _create_dataframe(columns=columns)

    if isinstance(tags, str):
        tags = [tags]

    scope = scope.capitalize()
    if scope not in ["Tenant", "Domain"]:
        raise ValueError(
            f"{icons.red_dot} Invalid scope '{scope}'. Valid options: ['Tenant', 'Domain']."
        )

    domain_id = None
    if scope == "Domain":
        if domain is None:
            raise ValueError(
                f"{icons.red_dot} The 'domain' parameter is required when scope is 'Domain'."
            )
        from sempy_labs.admin._domains import resolve_domain_id

        domain_id = str(resolve_domain_id(domain))
    elif domain is not None:
        raise ValueError(
            f"{icons.red_dot} The 'domain' parameter can only be used when scope is 'Domain'."
        )

    # Check the length of the tags
    for tag in tags:
        if len(tag) > 40:
            raise ValueError(
                f"{icons.red_dot} The '{tag}' tag name is too long. It must be 40 characters or less."
            )

    # Check if the tags already exist. Tenant scope keeps the original tenant-wide check;
    # domain scope only checks the tags of the target domain.
    df = list_tags()
    if scope == "Domain":
        df = df[
            (df["Scope Type"] == "Domain")
            & (df["Domain Id"].str.lower() == domain_id.lower())
        ]
    existing_names = df["Tag Name"].tolist()
    existing_ids = df["Tag Id"].tolist()

    available_tags = [
        tag for tag in tags if tag not in existing_names and tag not in existing_ids
    ]
    unavailable_tags = [
        tag for tag in tags if tag in existing_names or tag in existing_ids
    ]

    if unavailable_tags:
        _print_status(
            f"{icons.warning} The following tags already exist: {unavailable_tags}"
        )
    if not available_tags:
        _print_status(f"{icons.info} No new tags to create.")
        return df_created

    payload = {
        "createTagsRequest": [{"displayName": name} for name in available_tags],
    }
    if scope == "Domain":
        payload["scope"] = {"type": "Domain", "domainId": domain_id}

    response = _base_api(
        request="/v1/admin/tags/bulkCreateTags",
        client="fabric_sp",
        method="post",
        payload=payload,
        status_codes=201,
    )

    rows = []
    for t in response.json().get("tags", []):
        tag_scope = t.get("scope") or {}
        rows.append(
            {
                "Tag Name": t.get("displayName"),
                "Tag Id": t.get("id"),
                "Scope Type": tag_scope.get("type"),
                "Domain Id": tag_scope.get("domainId"),
            }
        )

    if rows:
        df_created = pd.DataFrame(rows, columns=list(columns.keys()))

    _print_status(f"{icons.green_dot} The '{available_tags}' tag(s) have been created.")

    return df_created


@log
def delete_tag(tag: str | UUID):
    """
    Deletes a tag.

    This is a wrapper function for the following API: `Tags - Delete Tag <https://learn.microsoft.com/rest/api/fabric/admin/tags/delete-tag>`_.

    Service Principal Authentication is supported (see `here <https://github.com/microsoft/semantic-link-labs/blob/main/notebooks/Service%20Principal.ipynb>`_ for examples).

    Parameters
    ----------
    tag : str | uuid.UUID
        The name or ID of the tag to delete.
    """

    tag_id = resolve_tag_id(tag)

    _base_api(request=f"/v1/admin/tags/{tag_id}", client="fabric_sp", method="delete")

    _print_status(f"{icons.green_dot} The '{tag}' tag has been deleted.")


@log
def update_tag(name: str, tag: str | UUID):
    """
    Updates the name of a tag.

    This is a wrapper function for the following API: `Tags - Update Tag <https://learn.microsoft.com/rest/api/fabric/admin/tags/update-tag>`_.

    Service Principal Authentication is supported (see `here <https://github.com/microsoft/semantic-link-labs/blob/main/notebooks/Service%20Principal.ipynb>`_ for examples).

    Parameters
    ----------
    name : str
        The new name of the tag.
    tag : str | uuid.UUID
        The name or ID of the tag to update.
    """

    tag_id = resolve_tag_id(tag)

    _base_api(
        request=f"/v1/admin/tags/{tag_id}",
        client="fabric_sp",
        method="patch",
        payload={"displayName": name},
    )

    _print_status(f"{icons.green_dot} The '{tag}' tag has been renamed to '{name}'.")
