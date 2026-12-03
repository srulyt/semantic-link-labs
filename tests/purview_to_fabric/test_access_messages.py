"""Messages that say what to do when the state, the connection or Purview is unavailable."""

import os

import pytest

from sempy_labs.migration._purview_to_fabric import _contract as contract
from sempy_labs.migration._purview_to_fabric._agent import PurviewToFabricSession
from sempy_labs.migration._purview_to_fabric._engine import MigrationBlockedError
from sempy_labs.migration._purview_to_fabric._state import (
    MemoryStateStore,
    UnsupportedTableError,
    _query_delta,
    classify_read_error,
)
from tests.purview_to_fabric import fakes
from tests.purview_to_fabric.test_delegation import _adi, _ren
from tests.purview_to_fabric.test_plan_storage import _LocalLakehouse, _first


class DeltaProtocolError(Exception):
    """Stands in for deltalake's error (the classifier goes by its name)."""


@pytest.mark.parametrize(
    "error,kind",
    [
        (
            DeltaProtocolError(
                "The table has set these reader features: {'deletionVectors'} but "
                "these are not yet supported by the deltalake reader."
            ),
            "feature",
        ),
        (UnsupportedTableError("deletion vectors"), "feature"),
        (PermissionError("denied"), "access"),
        (OSError("HTTP 403 AuthorizationPermissionMismatch"), "access"),
        (ImportError("No module named 'deltalake'"), "package"),
        (TimeoutError("read timed out"), "other"),
    ],
)
def test_state_read_errors_are_told_apart(error, kind):
    assert classify_read_error(error) == kind


class _OldReaderStore(MemoryStateStore):
    def list_migrations(self):
        raise DeltaProtocolError(
            "The table has set these reader features: {'deletionVectors'} but these "
            "are not yet supported by the deltalake reader."
        )


def test_an_unsupported_table_feature_is_not_reported_as_missing_access():
    session, _ = fakes.make_session(store=_OldReaderStore())
    message = session.connect()["message"]
    assert "deletion vectors" in message and "deltalake>=1.6" in message
    assert "Your access was not the problem" in message
    assert "with your access" not in message


def test_fabric_written_state_with_deletion_vectors_is_read(tmp_path):
    """Fabric Spark creates every table with the deletion-vectors reader feature,
    which deltalake's pyarrow reader refuses; the state is read with its query engine.
    """

    deltalake = pytest.importorskip("deltalake")
    session, _ = fakes.make_session(
        store=_LocalLakehouse(str(tmp_path)),
        fabric=fakes.FakeFabric(),
        fabric_assets=True,
    )
    session.connect()
    session.inventory()
    plan = session.plan()
    for name in os.listdir(tmp_path):
        table = deltalake.DeltaTable(str(tmp_path / name))
        table.alter.add_feature(
            deltalake.TableFeatures.DeletionVectors,
            allow_protocol_versions_increase=True,
        )
    reader, _ = fakes.make_session(
        store=_LocalLakehouse(str(tmp_path)),
        fabric=session.fabric,
        migration_id=session.state.migration["migration_id"],
    )
    assert not reader.connect()["blocked"]
    assert len(reader.state.records("source_objects")) == len(
        session.state.records("source_objects")
    )
    assert contract.canonical_json(reader.saved_operations()) == (
        contract.canonical_json(plan["operations"])
    )
    some = [op["op_id"] for op in plan["operations"][:3]]
    assert sorted(reader.saved_operations(some)) == sorted(some)
    # Recording a decision on such tables still works (appends are supported).
    reader.assign([_first(plan, status="ready")], actor="ren@contoso.com")
    assert reader.latest_plan()["revision"] == plan["revision"] + 1


def test_query_filters_quote_values(tmp_path):
    deltalake = pytest.importorskip("deltalake")
    import pyarrow as pa

    path = str(tmp_path / "t")
    deltalake.write_deltalake(
        path, pa.table({"op_id": ["tag|O'Brien", "x"], "n": [1, 2]}), mode="append"
    )
    table = deltalake.DeltaTable(path)
    rows = _query_delta(table, [("op_id", "in", ["tag|O'Brien"])], ["n"])
    assert rows.to_dict(orient="records") == [{"n": 1}]
    assert _query_delta(table, [("op_id", "in", [])], ["n"]).empty
    injected = _query_delta(table, [("op_id", "=", "x' OR '1'='1")], None)
    assert injected.empty


def test_an_unconnected_agent_session_says_how_to_connect():
    session, _ = fakes.make_session(fabric=fakes.FakeFabric(), fabric_assets=True)
    agent = PurviewToFabricSession(session, agent="Test Agent")
    with pytest.raises(
        MigrationBlockedError, match=r"Call connect\(\) on this session"
    ):
        agent.plan()
    agent.connect()
    agent.inventory()
    assert agent.plan()["revision"] == 1


def test_without_purview_the_tool_points_to_a_service_principal_or_device_code():
    _, store, fabric, _ = _adi()
    ren, _ = _ren(store, fabric, purview=False)
    detail = ren.connection["source_access"]["detail"]
    assert "Service principal (Key Vault)" in detail and "device code" in detail
    with pytest.raises(
        MigrationBlockedError, match="Service principal \\(Key Vault\\)"
    ):
        ren.inventory()
    agent = PurviewToFabricSession(ren, agent="Test Agent")
    with pytest.raises(MigrationBlockedError, match="purview_auth='device_code'"):
        agent.inventory()
