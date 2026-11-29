"""Run one test-kit case (``expected[area][case]``) against the live tenant.

A case is data; this module interprets it, so new fixtures need no harness code.
Case contract (every key optional unless stated):

``persona``
    Persona name from ``facts.personas`` (default ``facts.operator``).
``state``
    Name of a shared migration state; cases with the same name share one state store
    in run order (evolution rounds, handoffs). Default: a fresh state per case.
``mutate_round``
    Run the kit's mutation command for this round first (``facts.mutate_command``,
    default ``python -m p2f_testkit.mutate {round}``).
``inventory``
    Run an inventory (default: when the persona has Purview access).
``decisions``
    ``[{"op": <op selector>, "aspect": str, "value": any}]`` recorded before approval.
``execute``
    ``true`` or ``{"kinds": [...], "op": <op selector>}``: approve the matching ready
    operations inside ``facts.write_scope`` and run them; a rerun must write nothing.
``undo``
    After execution, plan, approve and run the undo of everything this case did;
    ``attest_reviews`` records the reviews the tool asks for. A repeated undo must
    write nothing and the in-scope Fabric snapshot must equal the one taken before.
``expect``
    Assertions, see :func:`check`.

An op selector is ``{"kind": str, "source": <qualified name or name>, "op_id_prefix": str}``.
"""

import shlex
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

from tests.purview_to_fabric.live import harness

READY = "ready"


class CaseFailure(AssertionError):
    pass


def _expect(condition: bool, message: str, failures: List[str]) -> None:
    if not condition:
        failures.append(message)


def _source_object(session, ref: str) -> Optional[Dict[str, Any]]:
    snapshot = session.state.latest_snapshot()
    objects = (
        session.state.records("source_objects", snapshot_id=snapshot["snapshot_id"])
        if snapshot
        else []
    )
    return next(
        (
            o
            for o in objects
            if ref in (o.get("qualified_name"), o.get("name"), o.get("object_key"))
        ),
        None,
    )


def select_ops(session, selector: Dict[str, Any]) -> List[Dict[str, Any]]:
    key = None
    if selector.get("source"):
        obj = _source_object(session, selector["source"])
        key = obj["object_key"] if obj else "<missing source>"
    return [
        op
        for op in session.plan()["operations"]
        if (not selector.get("kind") or op["kind"] == selector["kind"])
        and (
            not selector.get("op_id_prefix")
            or op["op_id"].startswith(selector["op_id_prefix"])
        )
        and (key is None or key in (op.get("source_keys") or []))
    ]


def in_scope(op: Dict[str, Any], scope: "harness.WriteScope") -> bool:
    dest = op.get("destination") or {}
    after = op.get("after") if isinstance(op.get("after"), dict) else {}
    if op["kind"] in ("reuse_domain", "reuse_tag"):
        return True
    if op["kind"] == "create_domain":
        return after.get("name") in scope.domain_names
    if op["kind"] == "create_tag":
        return after.get("name") in scope.tag_names
    workspace = dest.get("workspace_id")
    return bool(workspace) and workspace in scope.workspaces | scope.landing


def mutate(config: "harness.LiveConfig", round_number: int) -> None:
    template = (
        config.facts.get("mutate_command")
        or f"{shlex.quote(sys.executable)} -m p2f_testkit.mutate {{round}}"
    )
    command = template.format(round=round_number, manifest=config.path or "")
    completed = subprocess.run(
        command, shell=True, capture_output=True, text=True, timeout=7200
    )
    if completed.returncode:
        raise RuntimeError(
            f"Mutation round {round_number} failed: {completed.stderr[-1500:]}"
        )


def run_case(
    config: "harness.LiveConfig",
    area: str,
    case: str,
    spec: Dict[str, Any],
    states: Dict[str, str],
) -> Dict[str, Any]:
    """Run one case; return its measurements and failures (an empty list means it passed)."""

    persona = spec.get("persona") or config.facts["operator"]
    state_dir = (
        states.setdefault(spec["state"], harness.new_state_dir())
        if spec.get("state")
        else harness.new_state_dir()
    )
    result: Dict[str, Any] = {
        "area": area,
        "case": case,
        "persona": persona,
        "failures": [],
        "measurements": {},
    }
    failures, measure = result["failures"], result["measurements"]
    if spec.get("mutate_round") is not None:
        mutate(config, int(spec["mutate_round"]))
    with harness.write_guard(config) as scope, harness.as_persona(config, persona):
        before = harness.snapshot(config) if spec.get("execute") else None
        session = harness.make_session(config, persona, state_dir)
        connection = session.connect()
        measure["connect_blocked"] = connection["blocked"]
        expect = spec.get("expect") or {}
        if connection["blocked"]:
            check_connect(expect, connection, failures)
            return result
        snapshot = None
        if spec.get("inventory", config.persona_has_purview(persona)):
            started = time.perf_counter()
            snapshot = session.inventory()
            measure["inventory_seconds"] = round(time.perf_counter() - started, 1)
            measure["objects"] = sum((snapshot.get("counts") or {}).values())
            measure["changes"] = snapshot.get("changes_since_previous")
        for decision in spec.get("decisions") or []:
            for op in select_ops(session, decision["op"]):
                session.decide(
                    op["op_id"],
                    decision["aspect"],
                    decision["value"],
                    reason=f"live case {case}",
                )
        check(session, snapshot, connection, expect, failures, measure)
        if spec.get("execute"):
            execute_and_undo(config, session, spec, scope, before, failures, measure)
    result["writes"] = len(scope.writes())
    return result


def check_connect(
    expect: Dict[str, Any], connection: Dict[str, Any], failures: List[str]
) -> None:
    _expect(
        expect.get("connect_blocked", False),
        f"connect was blocked: {connection['message']}",
        failures,
    )
    if expect.get("connect_message_contains"):
        _expect(
            expect["connect_message_contains"] in (connection["message"] or ""),
            "connect message",
            failures,
        )


def check(
    session,
    snapshot,
    connection,
    expect: Dict[str, Any],
    failures: List[str],
    measure: Dict[str, Any],
) -> None:
    """Assertions of ``expect`` (every key optional)."""

    if "connect_blocked" in expect:
        _expect(
            not expect["connect_blocked"],
            "connect was expected to be blocked",
            failures,
        )
    if snapshot is None:
        return
    coverage = session.coverage()
    measure["by_disposition"] = coverage["by_disposition"]
    measure["coverage_complete"] = coverage["visibility"]["complete"]
    _expect(
        coverage["total_objects"] == sum(coverage["by_disposition"].values()),
        "dispositions do not add up to the total",
        failures,
    )
    if "coverage_complete" in expect:
        _expect(
            coverage["visibility"]["complete"] == expect["coverage_complete"],
            "coverage completeness",
            failures,
        )
    extractions = {
        e["entity"]: e["status"]
        for e in session.state.records(
            "extractions", snapshot_id=snapshot["snapshot_id"]
        )
    }
    for entity, status in (expect.get("scopes") or {}).items():
        _expect(
            extractions.get(entity) == status,
            f"scope {entity}: {extractions.get(entity)} != {status}",
            failures,
        )
    if "min_objects" in expect:
        _expect(
            measure["objects"] >= expect["min_objects"],
            f"objects {measure['objects']} < {expect['min_objects']}",
            failures,
        )
    for object_type, minimum in (expect.get("objects_by_type_min") or {}).items():
        count = (snapshot.get("counts") or {}).get(object_type, 0)
        _expect(count >= minimum, f"{object_type}: {count} < {minimum}", failures)
    for disposition, minimum in (expect.get("dispositions_min") or {}).items():
        count = coverage["by_disposition"].get(disposition, 0)
        _expect(count >= minimum, f"{disposition}: {count} < {minimum}", failures)
    if "max_inventory_seconds" in expect:
        _expect(
            measure["inventory_seconds"] <= expect["max_inventory_seconds"],
            "inventory too slow",
            failures,
        )
    for key, value in (expect.get("changes") or {}).items():
        actual = (measure.get("changes") or {}).get(key.replace("_min", ""))
        ok = actual is not None and (
            actual >= value if key.endswith("_min") else actual == value
        )
        _expect(ok, f"changes.{key}: {actual} vs {value}", failures)
    if expect.get("partner_consideration") is not None:
        _expect(
            bool(coverage.get("partner_consideration"))
            == expect["partner_consideration"],
            "partner consideration",
            failures,
        )
    if "readiness_gaps_min" in expect:
        gaps = len(session.retirement_readiness()["gaps"])
        _expect(
            gaps >= expect["readiness_gaps_min"], f"readiness gaps {gaps}", failures
        )
    outcomes = {a["object_key"]: a for a in coverage["assets"]}
    for item in expect.get("objects") or []:
        ref = item.get("qualified_name") or item.get("name")
        obj = _source_object(session, ref)
        if obj is None:
            failures.append(f"source object not inventoried: {ref}")
            continue
        if "disposition" in item:
            actual = (outcomes.get(obj["object_key"]) or {}).get("disposition")
            _expect(
                actual == item["disposition"],
                f"{ref}: disposition {actual} != {item['disposition']}",
                failures,
            )
        if "op_kind" in item:
            ops = select_ops(session, {"kind": item["op_kind"], "source": ref})
            _expect(bool(ops), f"{ref}: no {item['op_kind']} operation", failures)
            if ops and item.get("op_status_in"):
                _expect(
                    ops[0]["status"] in item["op_status_in"],
                    f"{ref}: {ops[0]['status']} not in {item['op_status_in']}",
                    failures,
                )
        if item.get("no_ops"):
            ops = [
                op
                for op in session.plan()["operations"]
                if obj["object_key"] in (op.get("source_keys") or [])
            ]
            _expect(
                not ops,
                f"{ref}: unexpected operations {[o['kind'] for o in ops]}",
                failures,
            )
    if "approve_refused" in expect:
        try:
            session.approve()
            refused = False
        except Exception:
            refused = True
        _expect(refused == expect["approve_refused"], "approval refusal", failures)


def execute_and_undo(
    config, session, spec, scope, before, failures: List[str], measure: Dict[str, Any]
) -> None:
    selector = spec["execute"] if isinstance(spec["execute"], dict) else {}
    candidates = select_ops(session, selector.get("op") or {})
    kinds = set(selector.get("kinds") or [])
    wanted = [
        op["op_id"]
        for op in candidates
        if op["status"] == READY
        and in_scope(op, scope)
        and (not kinds or op["kind"] in kinds)
    ]
    measure["approved"] = len(wanted)
    if not wanted:
        failures.append("nothing in scope was ready to execute")
        return
    session.approve(wanted)
    mark = len(scope.log)
    _until_done(session.execute)
    measure["writes"] = len(scope.writes(mark))
    statuses = {
        op_id: (session.state.get("tasks", op_id) or {}).get("status")
        for op_id in wanted
    }
    measure["task_statuses"] = sorted(set(statuses.values()), key=str)
    minimum = (spec.get("expect_after_execute") or {}).get("applied_min", 1)
    _expect(
        sum(1 for s in statuses.values() if s == "applied") >= minimum,
        f"applied < {minimum}: {statuses}",
        failures,
    )
    mark = len(scope.log)
    session.execute()
    _expect(not scope.writes(mark), "a rerun wrote again", failures)
    if not spec.get("undo", True):
        return
    candidates = [
        t["task_id"] for t in session.undo_candidates() if t["task_id"] in wanted
    ]
    plan = session.plan_undo(candidates)
    reviews = [
        op["op_id"]
        for op in plan["operations"]
        if any("record the review" in b for b in op["blockers"])
    ]
    if reviews and spec.get("attest_reviews"):
        session.decide_many(
            [(op_id, "attest", True) for op_id in reviews], reason="live case review"
        )
    session.approve_undo()
    _until_done(session.execute_undo)
    after = harness.snapshot(config)
    diff = harness.differences(before, after)
    measure["restore_differences"] = len(diff)
    _expect(not diff, "not restored: " + "; ".join(diff[:5]), failures)
    mark = len(scope.log)
    session.plan_undo(candidates)
    session.approve_undo()
    session.execute_undo()
    _expect(not scope.writes(mark), "a repeated undo wrote again", failures)


def _until_done(step, rounds: int = 30) -> None:
    for _ in range(rounds):
        if not (step() or {}).get("remaining"):
            return
        time.sleep(5)
