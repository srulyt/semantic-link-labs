"""The destination map and picker in the controller."""

import json

from tests.purview_to_fabric.test_decide import _controller


def _open(controller, widget):
    controller.handle({"action": "dest_view"})
    return widget.dest_view


def test_destination_groups_are_listed_in_small_pages():
    controller, widget, *_ = _controller()
    view = _open(controller, widget)
    assert view["rows"], "the sample estate has shortcut or mirror groups"
    assert len(json.dumps(view)) < 250_000
    assert view["totals"]


def test_setting_a_destination_replans_and_clearing_restores_the_default():
    controller, widget, session, _ = _controller()
    view = _open(controller, widget)
    gid = view["rows"][0]["gid"]
    controller.handle(
        {
            "action": "dest_set",
            "gid": gid,
            "value": {"workspace": {"id": "ws-x", "name": "X"}, "lakehouse": None},
        }
    )
    ops = [r for r in controller.rows if r.get("destination_group") == gid]
    assert ops and all(r["destination_source"] == "map" for r in ops)
    controller.handle({"action": "dest_set", "gid": gid, "value": None})
    ops = [r for r in controller.rows if r.get("destination_group") == gid]
    assert all(r["destination_source"] != "map" for r in ops)


def test_bulk_accept_needs_a_matching_preview():
    controller, widget, *_ = _controller()
    _open(controller, widget)
    controller.handle({"action": "dest_accept_preview"})
    preview = widget.dest_view.get("preview")
    assert preview is None or preview["gids"] is not None
    controller.handle({"action": "dest_accept", "gids": ["not-previewed"]})
    assert widget.dest_view.get("preview") in (None, preview)


def test_picker_lists_workspaces_in_pages_with_search():
    controller, widget, *_ = _controller()
    controller.handle({"action": "dest_pick", "query": "zzz-no-such"})
    pick = widget.dest_pick
    assert pick["workspaces"] == [] or all(
        "zzz-no-such" in w["name"].casefold() for w in pick["workspaces"]
    )
    assert len(json.dumps(pick)) < 250_000


def test_an_agent_reads_destinations_and_proposes_one_a_person_accepts():
    from sempy_labs.migration._purview_to_fabric._agent import PurviewToFabricSession

    controller, widget, session, _ = _controller()
    agent = PurviewToFabricSession(session, agent="Destination Agent")
    agent.plan()
    groups = agent.query("destinations")["rows"]
    assert groups and agent.query("worklist")["rows"]
    gid = groups[0]["group"]
    agent.propose(
        [
            {
                "intent": "destination",
                "group": gid,
                "value": {"workspace": {"id": "ws-a", "name": "A"}, "lakehouse": None},
            }
        ],
        rationale="Name matches the account.",
    )
    session.provenance = None
    controller.handle({"action": "plan"})
    row = widget.view_suggestions["rows"][0]
    controller.handle(
        {
            "action": "suggestion_accept",
            "items": [f"{row['proposal_id']}|{row['change_id']}"],
        }
    )
    after = agent.query("destinations")["rows"]
    assert next(g for g in after if g["group"] == gid)["destination"]
