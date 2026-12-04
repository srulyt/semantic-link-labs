"""Incremental re-planning after decisions that are provably local.

A full plan reads the inventory, matches assets, reads the destination and plans
every operation; on a large estate that takes minutes. Most decisions recorded while
triaging (assignee, wave, priority, review status, include or exclude) change only a
few fields that planning derives at its very end. This module re-derives exactly
those fields from the last full plan:

* organization (assignment, wave, priority and the approval fingerprint that covers
  them) is recomputed for every operation from the current decisions;
* ``included`` is updated for operations whose include decision changed, and the
  dependency propagation and the steps after it (permissions, source availability,
  changes in Fabric) are replayed for every operation from the state they had before
  propagation.

Anything else (a changed decision another planning step reads, a new inventory,
another task outcome, a conflict appearing or resolving, an operation whose
``included`` other planning reads, an old destination read) is not local, and the
caller plans in full. The result equals a full re-plan over the same destination
reads; ``tests/purview_to_fabric/test_incremental.py`` checks that for every kind of
change.
"""

import pickle
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from sempy_labs.migration._purview_to_fabric import _contract as contract
from sempy_labs.migration._purview_to_fabric._planning import (
    Decisions,
    fingerprint,
    plan_fingerprint,
    propagate_dependencies,
    set_fingerprint,
)

# Decision aspects no planning step reads (a conflict on them is still checked).
NO_PLAN_EFFECT = frozenset({"review", "rule", "view", "visit", "auth", "evidence"})
# Aspects planning reads only to organize operations (fields and fingerprint).
ORGANIZATION = frozenset({"assign", "wave", "priority", "bind"})
INCLUDE = "include"
# Decisions on one shortcut that only that shortcut's planning reads.
SHORTCUT_ASPECTS = frozenset(
    {"connection", "representation", "value", "storage_path", "workspace", "lakehouse"}
)
MAX_LOCAL_REBUILD = 10000
# The destination is re-read by a full plan; an incremental plan reuses the reads of
# the last full plan for at most this long.
MAX_AGE_SECONDS = 30 * 60


class NotLocal(Exception):
    """The change needs a full re-plan."""


def tasks_key(state: contract.MigrationState) -> str:
    return contract.payload_hash(
        sorted(
            [t["task_id"], t.get("revision"), t.get("status")]
            for t in state.records("tasks")
        )
    )


def destination_key(state: contract.MigrationState) -> str:
    return contract.payload_hash((state.migration or {}).get("destination"))


def _decision_index(decisions: Decisions) -> Dict[Tuple[str, str], str]:
    return {key: record["decision_id"] for key, record in decisions._latest.items()}


def _conflict_index(decisions: Decisions) -> Dict[Tuple[str, str], List[str]]:
    return {
        key: sorted(r["decision_id"] for r in group)
        for key, group in decisions.conflicts.items()
    }


class PlanCache:
    """What an incremental plan starts from: the last full (or patched) plan."""

    def __init__(
        self,
        planner: Any,
        operations: List[Dict[str, Any]],
        deferred: List[Dict[str, Any]],
        matches: List[Dict[str, Any]],
        aliases: Dict[str, str],
        presence: Dict[str, Optional[bool]],
        state: contract.MigrationState,
        snapshot_id: str,
    ):
        self.planner = planner
        self.blob = pickle.dumps(operations, protocol=pickle.HIGHEST_PROTOCOL)
        self.deferred = deferred
        self.matches = matches
        self.aliases = dict(aliases)
        self.presence = dict(presence)
        self.snapshot_id = snapshot_id
        self.tasks_key = tasks_key(state)
        self.destination_key = destination_key(state)
        self.decisions = _decision_index(planner.decisions)
        self.conflicts = _conflict_index(planner.decisions)
        self.built_at = time.monotonic()

    def operations(self) -> List[Dict[str, Any]]:
        """A private copy of the cached operations."""

        return pickle.loads(self.blob)

    def valid_for(self, state: contract.MigrationState) -> bool:
        snapshot = state.latest_snapshot()
        return (
            snapshot is not None
            and snapshot["snapshot_id"] == self.snapshot_id
            and time.monotonic() - self.built_at <= MAX_AGE_SECONDS
            and tasks_key(state) == self.tasks_key
            and destination_key(state) == self.destination_key
        )


def changed_keys(cache: PlanCache, decisions: Decisions) -> Set[Tuple[str, str]]:
    now = _decision_index(decisions)
    return {
        key
        for key in set(now) | set(cache.decisions)
        if now.get(key) != cache.decisions.get(key)
    }


def patch(
    cache: PlanCache,
    state: contract.MigrationState,
    post_steps: Any,
) -> Tuple[List[Dict[str, Any]], str]:
    """The plan's operations after the decisions recorded since ``cache``.

    ``post_steps(operations, presence)`` runs the planning steps after dependency
    propagation (permissions, source availability, changes in Fabric with the cached
    ``presence``). Raises :class:`NotLocal` when a full re-plan is needed.
    """

    if not cache.valid_for(state):
        raise NotLocal("the inventory, tasks, destination or reads changed")
    planner = cache.planner
    decisions = Decisions(state, cache.aliases)
    if _conflict_index(decisions) != cache.conflicts:
        raise NotLocal("a conflict appeared or was resolved")
    changed = changed_keys(cache, decisions)
    previous = planner.decisions
    includes = set()
    rebuild: Set[str] = set()
    groups: Set[str] = set()
    for subject, aspect in changed:
        if aspect in NO_PLAN_EFFECT or aspect in ORGANIZATION:
            continue
        # Locality is judged with the decisions the cached plan was built from.
        if aspect == INCLUDE and planner.include_is_local(subject):
            includes.add(subject)
            continue
        if aspect in SHORTCUT_ASPECTS and subject.startswith("shortcut|"):
            rebuild.add(subject)
            continue
        if aspect == "destination_map" and subject.startswith("destmap:"):
            groups.add(subject[len("destmap:") :])  # noqa: E203
            continue
        raise NotLocal(f"a '{aspect}' decision changes planning")
    planner.decisions = decisions
    saved_ops, saved_pre = planner.ops, dict(planner.pre_propagation)
    try:
        operations = cache.operations()
        rebuilt = _rebuild_shortcuts(cache, state, planner, operations, rebuild, groups)
        for op in operations:
            status, blockers, warnings, included = planner.pre_propagation[op["op_id"]]
            if op["op_id"] in includes:
                included = planner.edited_included(op["op_id"])
                planner.pre_propagation[op["op_id"]] = (
                    status,
                    blockers,
                    warnings,
                    included,
                )
            op["status"] = status
            op["blockers"] = list(blockers)
            op["warnings"] = list(warnings)
            op["included"] = included
            op.pop("drifted", None)
            planner.organize_fields(op)
        propagate_dependencies(operations)
        for op in operations:
            if op["op_id"] in rebuilt:
                op["core_fingerprint"] = fingerprint(op)
            set_fingerprint(op)
        post_steps(operations, cache.presence)
    except NotLocal:
        planner.decisions = previous
        planner.pre_propagation = saved_pre
        raise
    finally:
        planner.ops = saved_ops
    cache.blob = pickle.dumps(operations, protocol=pickle.HIGHEST_PROTOCOL)
    cache.decisions = _decision_index(decisions)
    return operations, plan_fingerprint(operations)


def _rebuild_shortcuts(
    cache: PlanCache,
    state: contract.MigrationState,
    planner: Any,
    operations: List[Dict[str, Any]],
    ids: Set[str],
    groups: Set[str],
) -> Set[str]:
    """Plan again the shortcut operations a connection, representation, name, path or
    destination-map decision changed, in place. A shortcut is planned from its own
    asset and decisions plus its group's map entry, so nothing else moves. Anything
    that would add, remove or reorder other operations (a planned create, a mirror, an
    applied or superseded operation) is not local."""

    from sempy_labs.migration._purview_to_fabric._coverage import source_for_type
    from sempy_labs.migration._purview_to_fabric._landing import (
        SHORTCUT_FAMILIES,
        LandingPlanner,
    )

    ids = set(ids)
    for op in operations:
        if groups and (
            op.get("destination_group") in groups
            or op.get("destination_account") in groups
        ):
            ids.add(op["op_id"])
    if not ids:
        return set()
    if len(ids) > MAX_LOCAL_REBUILD:
        raise NotLocal("too many shortcuts changed")
    index = {op["op_id"]: i for i, op in enumerate(operations)}
    landing = LandingPlanner(
        planner,
        cache.matches,
        ((state.migration or {}).get("destination") or {}).get("workspace_id"),
    )
    for op_id in sorted(ids):
        position = index.get(op_id)
        old = operations[position] if position is not None else None
        if (
            old is None
            or old.get("kind") not in ("create_shortcut", "reuse_shortcut")
            or old.get("status") in ("applied", "noop")
            or planner.chains.get(op_id)
            or old.get("supersedes")
        ):
            raise NotLocal(
                f"{op_id} cannot be re-planned alone ({old and old.get('kind')}/{old and old.get('status')})"
            )
        asset = planner.assets.get(op_id.split("|", 1)[1])
        source = (
            source_for_type(asset.get("source_type"), asset.get("qualified_name"))
            if asset
            else None
        )
        if asset is None or source not in SHORTCUT_FAMILIES:
            raise NotLocal("the shortcut's source is not a plain storage asset")
        planner.ops = [o for o in operations if o is not old]
        before = len(planner.ops)
        landing._plan_shortcut(source, asset)
        if len(planner.ops) != before + 1 or planner.ops[-1]["op_id"] != op_id:
            raise NotLocal("planning the shortcut changed other operations")
        new = planner.ops.pop()
        new.setdefault("base_op", op_id)
        planner.pre_propagation[op_id] = (
            new["status"],
            list(new["blockers"]),
            list(new["warnings"]),
            new["included"],
        )
        operations[position] = new
    return ids
