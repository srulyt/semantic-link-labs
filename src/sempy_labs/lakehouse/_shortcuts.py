import sempy.fabric as fabric
import pandas as pd
from sempy_labs._helper_functions import (
    _print_status,
    resolve_item_name_and_id,
    resolve_lakehouse_name_and_id,
    resolve_workspace_id,
    resolve_workspace_name_and_id,
    _base_api,
    _create_dataframe,
    resolve_workspace_name,
)
from sempy._utils._log import log
from typing import Optional
import sempy_labs._icons as icons
from uuid import UUID
from sempy.fabric.exceptions import FabricHTTPException

SHORTCUT_CONFLICT_POLICIES = (
    "Abort",
    "GenerateUniqueName",
    "CreateOrOverwrite",
    "OverwriteOnly",
)

# Maps the accepted (case-insensitive) 'source' values of create_shortcut to the API target property name.
_EXTERNAL_SHORTCUT_SOURCES = {
    "adlsgen2": "adlsGen2",
    "amazons3": "amazonS3",
    "azureblobstorage": "azureBlobStorage",
    "dataverse": "dataverse",
    "googlecloudstorage": "googleCloudStorage",
    "onedrivesharepoint": "oneDriveSharePoint",
    "s3compatible": "s3Compatible",
}

_EXTERNAL_SHORTCUT_SOURCE_TITLES = {
    "adlsGen2": "ADLS Gen2",
    "amazonS3": "Amazon S3",
    "azureBlobStorage": "Azure Blob Storage",
    "dataverse": "Dataverse",
    "googleCloudStorage": "Google Cloud Storage",
    "oneDriveSharePoint": "OneDrive/SharePoint",
    "s3Compatible": "S3 Compatible",
}

# OneLake does not allow '%' or '+' in shortcut names (https://learn.microsoft.com/fabric/onelake/onelake-shortcuts#limitations-and-considerations);
# path separators would be interpreted as part of the shortcut path.
_INVALID_SHORTCUT_NAME_CHARACTERS = ("%", "+", "/", "\\")


@log
def create_shortcut_onelake(
    table_name: str,
    source_workspace: str | UUID,
    destination_lakehouse: Optional[str | UUID] = None,
    destination_workspace: Optional[str | UUID] = None,
    shortcut_name: Optional[str] = None,
    source_item: str | UUID = None,
    source_item_type: str = "Lakehouse",
    source_path: str = "Tables",
    destination_path: str = "Tables",
    shortcut_conflict_policy: Optional[str] = None,
    **kwargs,
):
    """
    Creates a `shortcut <https://learn.microsoft.com/fabric/onelake/onelake-shortcuts>`_ to a delta table in OneLake.

    This is a wrapper function for the following API: `OneLake Shortcuts - Create Shortcut <https://learn.microsoft.com/rest/api/fabric/core/onelake-shortcuts/create-shortcut>`_.

    Service Principal Authentication is supported (see `here <https://github.com/microsoft/semantic-link-labs/blob/main/notebooks/Service%20Principal.ipynb>`_ for examples).

    Parameters
    ----------
    table_name : str
        The table name for which a shortcut will be created.
    source_workspace : str | uuid.UUID
        The name or ID of the Fabric workspace in which the source data store exists.
    destination_lakehouse : str | uuid.UUID, default=None
        The Fabric lakehouse in which the shortcut will be created.
        Defaults to None which resolves to the lakehouse attached to the notebook.
    destination_workspace : str | uuid.UUID, default=None
        The name or ID of the Fabric workspace in which the shortcut will be created.
        Defaults to None which resolves to the workspace of the attached lakehouse
        or if no lakehouse attached, resolves to the workspace of the notebook.
    shortcut_name : str, default=None
        The name of the shortcut 'table' to be created. This defaults to the 'table_name' parameter value.
    source_item : str | uuid.UUID, default=None
        The source Fabric data store item in which the table resides. Can be either the Name or ID of the item.
    source_item_type: str, default="Lakehouse"
        The source Fabric data store item type. Options are 'Lakehouse', 'Warehouse', 'MirroredDatabase', 'SQLDatabase', and 'KQLDatabase'.
    source_path : str, default="Tables"
        A string representing the full path to the table/file in the source lakehouse, including either "Files" or "Tables". Examples: Tables/FolderName/SubFolderName; Files/FolderName/SubFolderName.
    destination_path: str, default="Tables"
        A string representing the full path where the shortcut is created, including either "Files" or "Tables". Examples: Tables/FolderName/SubFolderName; Files/FolderName/SubFolderName.
    shortcut_conflict_policy : str, default=None
        When provided, it defines the action to take when a shortcut with the same name and path already exists. The default action is 'Abort'. Additional ShortcutConflictPolicy types may be added over time.
    """

    if source_item is None:
        if "source_lakehouse" in kwargs:
            source_item = kwargs.get("source_lakehouse")
        else:
            raise ValueError(
                f"{icons.red_dot} The 'source_item' parameter must be provided."
            )

    if not (source_path.startswith("Files") or source_path.startswith("Tables")):
        raise ValueError(
            f"{icons.red_dot} The 'source_path' parameter must be either 'Files' or 'Tables'."
        )
    if not (
        destination_path.startswith("Files") or destination_path.startswith("Tables")
    ):
        raise ValueError(
            f"{icons.red_dot} The 'destination_path' parameter must be either 'Files' or 'Tables'."
        )
    if not (
        source_item_type
        in ["Lakehouse", "Warehouse", "MirroredDatabase", "SQLDatabase", "KQLDatabase"]
    ):
        raise ValueError(
            f"{icons.red_dot} The 'source_item_type' parameter must be 'Lakehouse', 'Warehouse', 'MirroredDatabase', 'SQLDatabase', or 'KQLDatabase'"
        )

    source_workspace_name, source_workspace_id = resolve_workspace_name_and_id(
        source_workspace
    )

    source_item_name, source_item_id = resolve_item_name_and_id(
        item=source_item, type=source_item_type, workspace=source_workspace_id
    )

    destination_workspace_name, destination_workspace_id = (
        resolve_workspace_name_and_id(destination_workspace)
    )
    destination_lakehouse_name, destination_lakehouse_id = (
        resolve_lakehouse_name_and_id(
            lakehouse=destination_lakehouse, workspace=destination_workspace_id
        )
    )

    if shortcut_name is None:
        shortcut_name = table_name

    source_full_path = f"{source_path}/{table_name}"

    actual_shortcut_name = shortcut_name.replace(" ", "")

    payload = {
        "path": destination_path,
        "name": actual_shortcut_name,
        "target": {
            "oneLake": {
                "workspaceId": source_workspace_id,
                "itemId": source_item_id,
                "path": source_full_path,
            }
        },
    }

    # Check if the shortcut already exists
    try:
        response = _base_api(
            request=f"/v1/workspaces/{destination_workspace_id}/items/{destination_lakehouse_id}/shortcuts/{destination_path}/{actual_shortcut_name}",
            client="fabric_sp",
        )
        response_json = response.json()
        del response_json["target"]["type"]
        if response_json.get("target") == payload.get("target"):
            _print_status(
                f"{icons.info} The '{actual_shortcut_name}' shortcut already exists in the '{destination_lakehouse_name}' lakehouse within the '{destination_workspace_name}' workspace."
            )
            return
        else:
            raise ValueError(
                f"{icons.red_dot} The '{actual_shortcut_name}' shortcut already exists in the '{destination_lakehouse_name} lakehouse within the '{destination_workspace_name}' workspace but has a different source."
            )
    except FabricHTTPException:
        pass

    url = f"/v1/workspaces/{destination_workspace_id}/items/{destination_lakehouse_id}/shortcuts"

    if shortcut_conflict_policy:
        if shortcut_conflict_policy not in SHORTCUT_CONFLICT_POLICIES:
            raise ValueError(
                f"{icons.red_dot} The 'shortcut_conflict_policy' parameter must be one of the following strings: {SHORTCUT_CONFLICT_POLICIES}."
            )
        url += f"?shortcutConflictPolicy={shortcut_conflict_policy}"

    _base_api(
        request=url,
        payload=payload,
        status_codes=201,
        method="post",
        client="fabric_sp",
    )

    _print_status(
        f"{icons.green_dot} The shortcut '{shortcut_name}' was created in the '{destination_lakehouse_name}' lakehouse within the '{destination_workspace_name}' workspace. It is based on the '{table_name}' table in the '{source_item_name}' {source_item_type} within the '{source_workspace_name}' workspace."
    )


@log
def create_shortcut(
    shortcut_name: str,
    location: Optional[str] = None,
    subpath: Optional[str] = None,
    source: Optional[str] = None,
    connection_id: Optional[str | UUID] = None,
    lakehouse: Optional[str | UUID] = None,
    workspace: Optional[str | UUID] = None,
    path: str = "Tables",
    shortcut_conflict_policy: Optional[str] = None,
    target_properties: Optional[dict] = None,
    validate_name: bool = False,
) -> dict:
    """
    Creates a `shortcut <https://learn.microsoft.com/fabric/onelake/onelake-shortcuts>`_ to an external source
    (ADLS Gen2, Amazon S3, Azure Blob Storage, Dataverse, Google Cloud Storage, OneDrive/SharePoint or S3 compatible).

    This is a wrapper function for the following API: `OneLake Shortcuts - Create Shortcut <https://learn.microsoft.com/rest/api/fabric/core/onelake-shortcuts/create-shortcut>`_.

    Service Principal Authentication is supported (see `here <https://github.com/microsoft/semantic-link-labs/blob/main/notebooks/Service%20Principal.ipynb>`_ for examples).

    Parameters
    ----------
    shortcut_name : str
        The name of the shortcut.
    location : str, default=None
        The location (URL) of the target, e.g. 'https://contosoadlsaccount.dfs.core.windows.net'.
        Required for all sources except 'dataverse'.
    subpath : str, default=None
        The container and subfolder of the target, e.g. '/mycontainer/data/ContosoProducts'.
        Required for all sources except 'dataverse'.
    source : str
        The target source type. Valid options (case-insensitive): 'adlsGen2', 'amazonS3', 'azureBlobStorage',
        'dataverse', 'googleCloudStorage', 'oneDriveSharePoint', 's3Compatible'.
    connection_id: str | uuid.UUID
        The ID of the cloud connection used by the shortcut to connect to the target.
    lakehouse : str | uuid.UUID, default=None
        The Fabric lakehouse name or ID in which the shortcut will be created.
        Defaults to None which resolves to the lakehouse attached to the notebook.
    workspace : str | uuid.UUID, default=None
        The name or ID of the Fabric workspace in which the shortcut will be created.
        Defaults to None which resolves to the workspace of the attached lakehouse
        or if no lakehouse attached, resolves to the workspace of the notebook.
    path : str, default="Tables"
        The full path where the shortcut is created, including either "Files" or "Tables". Examples: Tables; Files/FolderName/SubFolderName.
    shortcut_conflict_policy : str, default=None
        When provided, it defines the action to take when a shortcut with the same name and path already exists.
        Valid options: 'Abort', 'GenerateUniqueName', 'CreateOrOverwrite', 'OverwriteOnly'. The API default is 'Abort'.
    target_properties : dict, default=None
        Additional properties for the target, merged into the target definition. For example,
        {"bucket": "my-bucket"} for 's3Compatible' or
        {"environmentDomain": "https://contoso.crm.dynamics.com", "tableName": "account", "deltaLakeFolder": "..."} for 'dataverse'.
    validate_name : bool, default=False
        If False (the default, for backward compatibility), spaces are removed from the shortcut name.
        If True, the shortcut name is used as provided and is validated instead: a ValueError is raised if it is empty,
        contains '%', '+', '/' or '\\', or contains spaces while the shortcut is created in the 'Tables' folder
        (OneLake does not recognize such shortcuts as Delta tables).

    Returns
    -------
    dict
        The created shortcut, as returned by the API.
    """

    if source is None or connection_id is None:
        raise ValueError(
            f"{icons.red_dot} The 'source' and 'connection_id' parameters are required."
        )

    target_type = _EXTERNAL_SHORTCUT_SOURCES.get(source.lower())
    if target_type is None:
        raise ValueError(
            f"{icons.red_dot} The 'source' parameter must be one of these values: {list(_EXTERNAL_SHORTCUT_SOURCES.values())}."
        )

    if target_type != "dataverse" and (location is None or subpath is None):
        raise ValueError(
            f"{icons.red_dot} The 'location' and 'subpath' parameters are required for the '{source}' source."
        )

    if not (path.startswith("Files") or path.startswith("Tables")):
        raise ValueError(
            f"{icons.red_dot} The 'path' parameter must start with either 'Files' or 'Tables'."
        )

    if (
        shortcut_conflict_policy
        and shortcut_conflict_policy not in SHORTCUT_CONFLICT_POLICIES
    ):
        raise ValueError(
            f"{icons.red_dot} The 'shortcut_conflict_policy' parameter must be one of the following strings: {SHORTCUT_CONFLICT_POLICIES}."
        )

    if validate_name:
        actual_shortcut_name = shortcut_name
        if not actual_shortcut_name or any(
            c in actual_shortcut_name for c in _INVALID_SHORTCUT_NAME_CHARACTERS
        ):
            raise ValueError(
                f"{icons.red_dot} The '{shortcut_name}' shortcut name is invalid. It must not be empty or contain any of these characters: {list(_INVALID_SHORTCUT_NAME_CHARACTERS)}."
            )
        if path.startswith("Tables") and " " in actual_shortcut_name:
            raise ValueError(
                f"{icons.red_dot} The '{shortcut_name}' shortcut name contains spaces, which are not supported for shortcuts in the 'Tables' folder."
            )
    else:
        actual_shortcut_name = shortcut_name.replace(" ", "")

    workspace_name, workspace_id = resolve_workspace_name_and_id(workspace)
    lakehouse_name, lakehouse_id = resolve_lakehouse_name_and_id(
        lakehouse=lakehouse, workspace=workspace_id
    )

    target = {"connectionId": str(connection_id)}
    if location is not None:
        target["location"] = location
    if subpath is not None:
        target["subpath"] = subpath
    if target_properties:
        target.update(target_properties)

    payload = {
        "path": path,
        "name": actual_shortcut_name,
        "target": {target_type: target},
    }

    url = f"/v1/workspaces/{workspace_id}/items/{lakehouse_id}/shortcuts"
    if shortcut_conflict_policy:
        url += f"?shortcutConflictPolicy={shortcut_conflict_policy}"

    response = _base_api(
        request=url,
        method="post",
        payload=payload,
        status_codes=[200, 201],
        client="fabric_sp",
    )

    result = response.json()
    source_title = _EXTERNAL_SHORTCUT_SOURCE_TITLES[target_type]
    target_description = (
        f"the '{subpath}' path in {source_title}"
        if subpath is not None
        else source_title
    )
    _print_status(
        f"{icons.green_dot} The shortcut '{result.get('name', actual_shortcut_name)}' was created in the '{lakehouse_name}' lakehouse within"
        f" the '{workspace_name}' workspace. It is based on {target_description}."
    )

    return result


@log
def delete_shortcut(
    shortcut_name: str,
    shortcut_path: str = "Tables",
    lakehouse: Optional[str] = None,
    workspace: Optional[str | UUID] = None,
):
    """
    Deletes a shortcut.

    This is a wrapper function for the following API: `OneLake Shortcuts - Delete Shortcut <https://learn.microsoft.com/rest/api/fabric/core/onelake-shortcuts/delete-shortcut>`_.

    Service Principal Authentication is supported (see `here <https://github.com/microsoft/semantic-link-labs/blob/main/notebooks/Service%20Principal.ipynb>`_ for examples).

    Parameters
    ----------
    shortcut_name : str
        The name of the shortcut.
    shortcut_path : str = "Tables"
        The path of the shortcut to be deleted. Must start with either "Files" or "Tables". Examples: Tables/FolderName/SubFolderName; Files/FolderName/SubFolderName.
    lakehouse : str | uuid.UUID, default=None
        The Fabric lakehouse name in which the shortcut resides.
        Defaults to None which resolves to the lakehouse attached to the notebook.
    workspace : str | UUID, default=None
        The name or ID of the Fabric workspace in which lakehouse resides.
        Defaults to None which resolves to the workspace of the attached lakehouse
        or if no lakehouse attached, resolves to the workspace of the notebook.
    """

    workspace_name, workspace_id = resolve_workspace_name_and_id(workspace)
    lakehouse_name, lakehouse_id = resolve_lakehouse_name_and_id(
        lakehouse=lakehouse, workspace=workspace_id
    )

    _base_api(
        request=f"/v1/workspaces/{workspace_id}/items/{lakehouse_id}/shortcuts/{shortcut_path}/{shortcut_name}",
        method="delete",
        client="fabric_sp",
    )

    _print_status(
        f"{icons.green_dot} The '{shortcut_name}' shortcut in the '{lakehouse}' within the '{workspace_name}' workspace has been deleted."
    )


@log
def reset_shortcut_cache(workspace: Optional[str | UUID] = None):
    """
    Deletes any cached files that were stored while reading from shortcuts.

    This is a wrapper function for the following API: `OneLake Shortcuts - Reset Shortcut Cache <https://learn.microsoft.com/rest/api/fabric/core/onelake-shortcuts/reset-shortcut-cache>`_.

    Service Principal Authentication is supported (see `here <https://github.com/microsoft/semantic-link-labs/blob/main/notebooks/Service%20Principal.ipynb>`_ for examples).

    Parameters
    ----------
    workspace : str | uuid.UUID, default=None
        The name or ID of the Fabric workspace.
        Defaults to None which resolves to the workspace of the attached lakehouse
        or if no lakehouse attached, resolves to the workspace of the notebook.
    """

    workspace_name, workspace_id = resolve_workspace_name_and_id(workspace)

    _base_api(
        request=f"/v1/workspaces/{workspace_id}/onelake/resetShortcutCache",
        method="post",
        client="fabric_sp",
        lro_return_status_code=True,
        status_codes=None,
    )

    _print_status(
        f"{icons.green_dot} The shortcut cache has been reset for the '{workspace_name}' workspace."
    )


@log
def list_shortcuts(
    lakehouse: Optional[str | UUID] = None,
    workspace: Optional[str | UUID] = None,
    path: Optional[str] = None,
) -> pd.DataFrame:
    """
    Shows all shortcuts which exist in a Fabric lakehouse and their properties.

    Parameters
    ----------
    lakehouse : str | uuid.UUID, default=None
        The Fabric lakehouse name or ID.
        Defaults to None which resolves to the lakehouse attached to the notebook.
    workspace : str | uuid.UUID, default=None
        The name or ID of the Fabric workspace in which lakehouse resides.
        Defaults to None which resolves to the workspace of the attached lakehouse
        or if no lakehouse attached, resolves to the workspace of the notebook.
    path: str, default=None
        The path within lakehouse where to look for shortcuts. If provided, must start with either "Files" or "Tables". Examples: Tables/FolderName/SubFolderName; Files/FolderName/SubFolderName.
        Defaults to None which will retun all shortcuts on the given lakehouse

    Returns
    -------
    pandas.DataFrame
        A pandas dataframe showing all the shortcuts which exist in the specified lakehouse.
    """

    workspace_id = resolve_workspace_id(workspace)
    lakehouse_name, lakehouse_id = resolve_lakehouse_name_and_id(
        lakehouse=lakehouse, workspace=workspace_id
    )

    columns = {
        "Shortcut Name": "string",
        "Shortcut Path": "string",
        "Source Type": "string",
        "Source Workspace Id": "string",
        "Source Workspace Name": "string",
        "Source Item Id": "string",
        "Source Item Name": "string",
        "Source Item Type": "string",
        "OneLake Path": "string",
        "Connection Id": "string",
        "Location": "string",
        "Bucket": "string",
        "SubPath": "string",
        "Source Properties Raw": "string",
    }
    df = _create_dataframe(columns=columns)

    # To improve performance create a dataframe to cache all items for a given workspace
    itm_clms = {
        "Id": "string",
        "Display Name": "string",
        "Description": "string",
        "Type": "string",
        "Workspace Id": "string",
    }
    source_items_df = _create_dataframe(columns=itm_clms)

    url = f"/v1/workspaces/{workspace_id}/items/{lakehouse_id}/shortcuts"

    if path is not None:
        url += f"?parentPath={path}"

    responses = _base_api(
        request=url,
        uses_pagination=True,
        client="fabric_sp",
    )

    sources = {
        "AdlsGen2": "adlsGen2",
        "AmazonS3": "amazonS3",
        "AzureBlobStorage": "azureBlobStorage",
        "Dataverse": "dataverse",
        "ExternalDataShare": "externalDataShare",
        "GoogleCloudStorage": "googleCloudStorage",
        "OneDriveSharePoint": "oneDriveSharePoint",
        "OneLake": "oneLake",
        "S3Compatible": "s3Compatible",
    }

    rows = []
    for r in responses:
        for i in r.get("value", []):
            tgt = i.get("target", {})
            tgt_type = tgt.get("type")
            connection_id = tgt.get(sources.get(tgt_type), {}).get("connectionId")
            location = tgt.get(sources.get(tgt_type), {}).get("location")
            sub_path = tgt.get(sources.get(tgt_type), {}).get("subpath")
            source_workspace_id = tgt.get(sources.get(tgt_type), {}).get("workspaceId")
            source_item_id = tgt.get(sources.get(tgt_type), {}).get("itemId")
            bucket = tgt.get(sources.get(tgt_type), {}).get("bucket")
            source_workspace_name = (
                resolve_workspace_name(
                    workspace_id=source_workspace_id, throw_error=False
                )
                if source_workspace_id is not None
                else None
            )
            # Cache and use it to getitem type and name
            source_item_type = None
            source_item_name = None
            try:
                dfI = source_items_df[
                    source_items_df["Workspace Id"] == source_workspace_id
                ]
                if dfI.empty:
                    dfI = fabric.list_items(workspace=source_workspace_id)
                    source_items_df = pd.concat(
                        [source_items_df, dfI], ignore_index=True
                    )

                dfI_filt = dfI[dfI["Id"] == source_item_id]
                if not dfI_filt.empty:
                    source_item_type = dfI_filt["Type"].iloc[0]
                    source_item_name = dfI_filt["Display Name"].iloc[0]
            except Exception:
                pass

            rows.append(
                {
                    "Shortcut Name": i.get("name"),
                    "Shortcut Path": i.get("path"),
                    "Source Type": tgt_type,
                    "Source Workspace Id": source_workspace_id,
                    "Source Workspace Name": source_workspace_name,
                    "Source Item Id": source_item_id,
                    "Source Item Name": source_item_name,
                    "Source Item Type": source_item_type,
                    "OneLake Path": tgt.get(sources.get("OneLake"), {}).get("path"),
                    "Connection Id": connection_id,
                    "Location": location,
                    "Bucket": bucket,
                    "SubPath": sub_path,
                    "Source Properties Raw": str(tgt),
                }
            )

    if rows:
        df = pd.DataFrame(rows, columns=list(columns.keys()))

    return df
