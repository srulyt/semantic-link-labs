from typing import Literal, List
from uuid import UUID
import pandas as pd
import sempy_labs._icons as icons
from sempy_labs.admin._basic_functions import (
    _resolve_workspace_name_and_id,
)
from sempy_labs.admin._items import (
    list_items,
)
from sempy_labs._helper_functions import (
    _is_valid_uuid,
    _base_api,
    _create_dataframe,
)
from sempy._utils._log import log


def _resolve_label_items(items: List[dict]) -> List[dict]:
    """
    Converts the 'items' parameter of the label functions into the API payload format.

    Each item may identify the item by its 'id' (the documented key) or by the legacy 'item' key,
    using either an item ID or an item name (which then requires 'type' and 'workspace').
    """

    resolved = []
    df = None

    for i in items:
        item = i.get("id")
        if item is None:
            item = i.get("item")
        type = i.get("type")
        workspace = i.get("workspace")
        if _is_valid_uuid(str(item)):
            resolved.append({"id": str(item), "type": type})
        else:
            # Only scan the tenant's items when a name needs to be resolved.
            if df is None:
                df = list_items()
            workspace_id = _resolve_workspace_name_and_id(workspace)[1]
            df_filtered = df[
                (df["Item Name"] == item)
                & (df["Type"] == type)
                & (df["Workspace Id"] == workspace_id)
            ]
            if df_filtered.empty:
                raise ValueError(
                    f"The item '{item}' of type '{type}' does not exist in workspace '{workspace}'."
                )
            resolved.append({"id": df_filtered["Item Id"].iloc[0], "type": type})

    return resolved


def _label_status_dataframe(response: dict) -> pd.DataFrame:

    columns = {
        "Item Id": "string",
        "Item Type": "string",
        "Status": "string",
    }
    df = _create_dataframe(columns=columns)

    rows = [
        {
            "Item Id": s.get("id"),
            "Item Type": s.get("type"),
            "Status": s.get("status"),
        }
        for s in response.get("itemsChangeLabelStatus", [])
    ]
    if rows:
        df = pd.DataFrame(rows, columns=list(columns.keys()))

    return df


@log
def bulk_set_labels(
    items: List[dict],
    label_id: UUID,
    assignment_method: Literal["Standard", "Priviledged"] = "Standard",
) -> pd.DataFrame:
    """
    Sets sensitivity labels on Fabric items.

    Note: Please use the sempy_labs.graph.resolve_sensitivity_label_id function to retrieve label IDs.

    This is a wrapper function for the following API: `Labels - Bulk Set Labels <https://learn.microsoft.com/rest/api/fabric/admin/labels/bulk-set-labels>`_.

    Parameters
    ----------
    items : List[dict]
        A list of dictionaries containing the item details.
        Each dictionary identifies the item by its 'id' (the legacy 'item' key is also accepted) and 'type'.
        If the 'id' is an item name rather than an item ID, the 'workspace' must also be provided.

        Example 1:
        items = [
            {
            "id": "fe472f5e-636e-4c10-a1c6-7e9edc0b542a",
            "type": "Dashboard"
            },
            {
            "id": "fe472f5e-636e-4c10-a1c6-7e9edc0b542c",
            "type": "Report"
            },
            {
            "id": "fe472f5e-636e-4c10-a1c6-7e9edc0b542e",
            "type": "SemanticModel"
            },
        ]

        Example 2:
        items = [
            {
            "id": "Dashboard 1",
            "type": "Dashboard",
            "workspace": "Sales Workspace"
            },
            {
            "id": "Sales Report",
            "type": "Report",
            "workspace": "Sales Workspace"
            },
            {
            "id": "KPI Model",
            "type": "SemanticModel",
            "workspace": "Workspace 2"
            },
        ]

    label_id : uuid.UUID
        The label ID, which must be in the user's label policy.
    assignment_method : typing.Literal["Standard", "Priviledged"], default="Standard"
        Specifies whether the assigned label was set by an automated process or manually. Additional tenant setting property types may be added over time.

    Returns
    -------
    pandas.DataFrame
        A pandas dataframe showing the label change status of each item (columns 'Item Id', 'Item Type' and 'Status').
    """

    if assignment_method not in ["Standard", "Priviledged"]:
        raise ValueError("assignment_method must be either 'Standard' or 'Priviledged'")

    payload = {"items": _resolve_label_items(items)}

    payload["labelId"] = str(label_id)
    payload["assignmentMethod"] = assignment_method

    response = _base_api(
        request="/v1/admin/items/bulkSetLabels", method="post", payload=payload
    )

    print(
        f"{icons.green_dot} Labels have been successfully set on the specified items."
    )

    return _label_status_dataframe(response.json())


@log
def bulk_remove_labels(
    items: List[dict],
):
    """
    Removes sensitivity labels from Fabric items.

    This is a wrapper function for the following API: `Labels - Bulk Remove Labels <https://learn.microsoft.com/rest/api/fabric/admin/labels/bulk-remove-labels>`_.

    Parameters
    ----------
    items : typing.List[dict]
        A list of dictionaries containing the item details.
        Each dictionary identifies the item by its 'id' (the legacy 'item' key is also accepted) and 'type'.
        If the 'id' is an item name rather than an item ID, the 'workspace' must also be provided.

        Example 1:
        items = [
            {
            "id": "fe472f5e-636e-4c10-a1c6-7e9edc0b542a",
            "type": "Dashboard"
            },
            {
            "id": "fe472f5e-636e-4c10-a1c6-7e9edc0b542c",
            "type": "Report"
            },
            {
            "id": "fe472f5e-636e-4c10-a1c6-7e9edc0b542e",
            "type": "SemanticModel"
            },
        ]

        Example 2:
        items = [
            {
            "id": "Dashboard 1",
            "type": "Dashboard",
            "workspace": "Sales Workspace"
            },
            {
            "id": "Sales Report",
            "type": "Report",
            "workspace": "Sales Workspace"
            },
            {
            "id": "KPI Model",
            "type": "SemanticModel",
            "workspace": "Workspace 2"
            },
        ]

    Returns
    -------
    pandas.DataFrame
        A pandas dataframe showing the label change status of each item (columns 'Item Id', 'Item Type' and 'Status').
    """

    payload = {"items": _resolve_label_items(items)}

    response = _base_api(
        request="/v1/admin/items/bulkRemoveLabels", method="post", payload=payload
    )

    print(
        f"{icons.green_dot} Labels have been successfully removed from the specified items."
    )

    return _label_status_dataframe(response.json())
