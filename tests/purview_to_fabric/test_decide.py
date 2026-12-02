"""Large-estate triage in the tool: work queues, groups, hiding, bulk changes, details."""

import copy
import json

from sempy_labs.migration._purview_to_fabric import _widget
from tests.purview_to_fabric import fakes
from tests.purview_to_fabric.test_widget import _stand_in


def _controller():
    widget = _stand_in()
    fabric = fakes.FakeFabric()
    session, _ = fakes.make_session(fabric=fabric, fabric_assets=True)
    controller = _widget.MigrationController(
        widget, lambda form: session, lambda: [], lambda ws: []
    )
    controller.handle(
        {
            "action": "connect",
            "form": {"purview_account": fakes.ACCOUNT, "lakehouse_id": "lh"},
        }
    )
    controller.handle({"action": "inventory"})
    controller.handle({"action": "plan"})
    return controller, widget, session, fabric


def _queue(controller, widget, queue, **params):
    controller.handle(
        dict({"action": "view", "view": "groups", "queue": queue}, **params)
    )
    return widget.view_groups


def test_operations_are_triaged_in_queues_and_groups():
    controller, widget, *_ = _controller()
    queues = widget.decide["queues"]
    assert queues["needs"] and queues["ready"]
    assert sum(
        queues[q] for q in ("needs", "ready", "blocked", "drifted", "done", "hidden")
    ) == len(controller.rows)
    page = _queue(controller, widget, "needs")
    assert page["rows_total"] == queues["needs"]
    assert sum(g["count"] for g in page["rows"]) == queues["needs"]
    group = page["rows"][0]
    assert sum(s["count"] for s in group["subs"]) == group["count"]
    facets = widget.decide["facets"]
    assert {v for v, _, _ in facets["kind"]} == {g["kind"] for g in page["rows"]}
    kind = facets["kind"][0][0]
    controller.handle({"action": "view", "view": "groups", "kind": kind})
    assert {g["kind"] for g in widget.view_groups["rows"]} == {kind}
    controller.handle(
        {
            "action": "view",
            "view": "items",
            "group": group["key"],
            "sub": group["subs"][0]["key"],
        }
    )
    controller.handle({"action": "view", "view": "groups", "queue": "needs"})
    controller.handle(
        {
            "action": "view",
            "view": "items",
            "group": group["key"],
            "sub": group["subs"][0]["key"],
        }
    )
    assert widget.view_items["total"] == group["subs"][0]["count"]


def test_hidden_operations_leave_the_plan_and_resurface_when_their_source_changes():
    controller, widget, session, _ = _controller()
    ready = next(r for r in controller.rows if r["queue"] == "ready")
    digest = widget.plan["ready_digest"]
    controller.handle(
        {
            "action": "bulk",
            "op": "defer",
            "until": "Wave 2",
            "selection": {"op_ids": [ready["op_id"]]},
        }
    )
    assert widget.status["message"].startswith("Deferred 1 operation(s)")
    row = next(r for r in controller.rows if r["op_id"] == ready["op_id"])
    assert row["queue"] == "hidden" and row["review"]["status"] == "deferred"
    assert row["review"]["until"] == "Wave 2" and not row["included"]
    # Approving what was shown before the deferral approves nothing (FR-11).
    controller.handle({"action": "approve", "ready_digest": digest})
    assert "nothing was approved" in widget.status["message"]
    hidden_before = _queue(controller, widget, "ready")["rows_total"]
    shown = _queue(controller, widget, "ready", show_hidden=True)["rows_total"]
    assert shown == hidden_before + 1 and widget.decide["hidden"] == 1

    # Excluding needs a reason; acknowledging a needs-decision operation hides it.
    needs = next(r for r in controller.rows if r["queue"] == "needs")
    controller.handle(
        {"action": "bulk", "op": "exclude", "selection": {"op_ids": [needs["op_id"]]}}
    )
    assert "needs a reason" in widget.status["message"]
    controller.handle(
        {
            "action": "bulk",
            "op": "acknowledge",
            "selection": {"op_ids": [needs["op_id"]]},
        }
    )
    assert (
        next(r for r in controller.rows if r["op_id"] == needs["op_id"])["queue"]
        == "hidden"
    )

    # The deferred operation's source changes in a new inventory: it comes back, flagged.
    state = session.state
    snapshot = state.latest_snapshot()
    op = controller._ctx.ops[ready["op_id"]]
    for key in op["source_keys"]:
        record = state.get("source_objects", f"{snapshot['snapshot_id']}|{key}")
        state.update(
            "source_objects", record["record_id"], payload_hash="changed-in-purview"
        )
    controller.handle({"action": "plan"})
    row = next(r for r in controller.rows if r["op_id"] == ready["op_id"])
    assert row["resurfaced"] and row["queue"] == "needs"
    controller.handle(
        {"action": "bulk", "op": "reopen", "selection": {"op_ids": [ready["op_id"]]}}
    )
    row = next(r for r in controller.rows if r["op_id"] == ready["op_id"])
    assert row["review"] is None and row["included"]


def test_bulk_changes_cover_exactly_the_matching_operations():
    controller, widget, *_ = _controller()
    page = _queue(controller, widget, "needs")
    group = (
        next(g for g in page["rows"] if g["count"] > 1)
        if any(g["count"] > 1 for g in page["rows"])
        else page["rows"][0]
    )
    stale = {"all": {"group": group["key"], "sub": "", "count": group["count"] + 5}}
    controller.handle(
        {"action": "bulk", "op": "wave", "wave": "W1", "selection": stale}
    )
    assert "changed (now" in widget.status["message"]
    assert not any(r.get("wave") == "W1" for r in controller.rows)
    exact = {"all": {"group": group["key"], "sub": "", "count": group["count"]}}
    controller.handle(
        {"action": "bulk", "op": "wave", "wave": "W1", "selection": exact}
    )
    assert sum(1 for r in controller.rows if r.get("wave") == "W1") == group["count"]


def test_a_group_decision_is_checked_per_operation():
    controller, widget, *_ = _controller()
    page = _queue(controller, widget, "needs")
    group = next(
        g
        for g in page["rows"]
        if (g.get("decisions") or [{}])[0].get("aspect") == "connection"
    )
    controller.handle(
        {
            "action": "bulk",
            "op": "set",
            "intent": "input",
            "aspect": "connection",
            "value": "conn-1",
            "selection": {
                "all": {"group": group["key"], "sub": "", "count": group["count"]}
            },
        }
    )
    assert "Recorded the change for" in widget.status["message"]
    decided = [r for r in controller.rows if r["kind"] == group["kind"]]
    assert all(
        any(
            i.get("aspect") == "connection" and i.get("value") == "conn-1"
            for i in controller._ctx.ops[r["op_id"]]["inputs"]
        )
        for r in decided
        if r["op_id"] in controller._ctx.ops
        and controller._ctx.ops[r["op_id"]].get("inputs")
    )


def test_the_detail_panel_explains_an_operation_and_records_small_edits():
    controller, widget, *_ = _controller()
    row = next(r for r in controller.rows if r["kind"] == "set_item_description")
    controller.handle({"action": "detail", "op_id": row["op_id"]})
    detail = widget.detail
    assert detail["operation"]["op_id"] == row["op_id"] and detail["source_objects"]
    assert "value" in detail["allowed"]
    controller.handle(
        {
            "action": "decide",
            "subject": row["op_id"],
            "aspect": "value",
            "value": "Edited before applying",
        }
    )
    assert widget.detail["operation"]["after"] == "Edited before applying"
    assert widget.detail["decisions"][-1]["aspect"] == "value"
    controller.handle({"action": "detail", "op_id": ""})
    assert widget.detail == {}


def test_large_estates_reach_the_browser_in_small_messages():
    """A 10k-operation plan over 130k objects: every value sent stays small."""

    class Recorder(type(_stand_in())):
        def __setattr__(self, name, value):
            super().__setattr__(name, value)
            if name != "sent":
                self.sent.append((name, len(json.dumps(value, default=str))))

    widget = Recorder(**vars(_stand_in()), sent=[])
    session, _ = fakes.make_session(fabric=fakes.FakeFabric(), fabric_assets=True)
    controller = _widget.MigrationController(
        widget, lambda form: session, lambda: [], lambda ws: []
    )
    controller.handle(
        {
            "action": "connect",
            "form": {"purview_account": fakes.ACCOUNT, "lakehouse_id": "lh"},
        }
    )
    controller.handle({"action": "inventory"})
    small = session.plan()
    coverage = session.coverage()
    assets = []
    for i in range(130_000 // len(coverage["assets"]) + 1):
        for a in coverage["assets"]:
            assets.append(
                dict(
                    a,
                    object_key=f"{a['object_key']}#{i}",
                    qualified_name=f"https://acct{i % 300}.dfs.core.windows.net/c/{i}",
                )
            )
    assets = assets[:130_000]
    ops = []
    n = 0
    while len(ops) < 10_000:
        for op in small["operations"]:
            op = copy.deepcopy(op)
            op["op_id"] = f"{op['op_id']}#{n}"
            op["base_op"] = op["op_id"]
            op["source_keys"] = [
                f"{k}#{n % len(assets)}" for k in op.get("source_keys") or []
            ]
            op["depends_on"] = []
            ops.append(op)
        n += 1
    ops = ops[:10_000]
    session.coverage = lambda *a, **k: dict(coverage, assets=assets)
    session.plan = lambda progress=None: dict(
        small, operations=ops, tasks={}, approved={}, approved_now={}
    )
    widget.sent.clear()
    controller.handle({"action": "inventory"})
    controller.handle({"action": "plan"})
    for queue in ("needs", "ready", "blocked", "hidden"):
        controller.handle(
            {"action": "view", "view": "groups", "queue": queue, "show_hidden": True}
        )
    group = widget.view_groups["rows"][0] if widget.view_groups["rows"] else None
    if group:
        controller.handle(
            {
                "action": "view",
                "view": "items",
                "group": group["key"],
                "sub": group["subs"][0]["key"],
            }
        )
    controller.handle({"action": "detail", "op_id": ops[0]["op_id"]})
    biggest = max(widget.sent, key=lambda s: s[1])
    assert biggest[1] < 1_000_000, biggest
    assert len(widget.view_groups["rows"]) <= 20
    assert all(len(g["subs"]) <= 25 for g in widget.view_groups["rows"])
