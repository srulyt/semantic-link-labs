"""At a glance: what each Purview object becomes in Fabric and where (Worklist tiers,
deferrals, curation outcomes, the picker's starting point, objects and concepts)."""

from sempy_labs.migration._purview_to_fabric import _destinations as destinations
from sempy_labs.migration._purview_to_fabric import _glance as glance
from tests.purview_to_fabric import happy_path
from tests.purview_to_fabric.test_decide import _controller
from tests.purview_to_fabric.test_landing import SQL, START, _prepare_sql, _session

DB_DESCRIPTION = (
    "mirror_description|azuresqldatabase|contoso-sales.database.windows.net|salesdb"
)
DB_LABEL = "mirror_label|azuresqldatabase|contoso-sales.database.windows.net|salesdb"


def _rows(widget):
    return widget.decide["worklist"]["rows"]


def test_the_worklist_leads_with_confident_decisions_then_impact():
    controller, widget, _ = happy_path.controller()
    rows = _rows(widget)
    order = [glance.TIER_ORDER[r["tier"]] for r in rows]
    assert order == sorted(order) and order[0] == 0
    high = [r for r in rows if r["tier"] == "high"]
    # Where things land first, then what they need, then what is kept for later.
    kinds = [r["type"] for r in high]
    assert (
        kinds.index("defer") > max(i for i, k in enumerate(kinds) if k != "defer") - 1
    )
    assert high[0]["title"] == "Sales" and high[0]["where"][-1]["n"] == "lh_sales"
    tiers = {t[0]: t[3] for t in widget.decide["worklist"]["tiers"]}
    assert tiers["high"] == len(high) and tiers["guided"] == 1


def test_every_row_says_what_becomes_what_and_where():
    controller, widget, _ = happy_path.controller()
    for row in _rows(widget):
        assert row["from"]["name"] and row["to"]["name"], row["id"]
    sales = next(
        r for r in _rows(widget) if r["type"] == "dest" and r["label"] == "Sales"
    )
    assert sales["to"]["name"] == "4 shortcuts, 1 mirrored database"
    assert [p["k"] for p in sales["where"]] == ["domain", "workspace", "lakehouse"]
    # A single object is named for itself, not for the server it is on.
    assert any(r["title"] == "SalesDB" for r in _rows(widget))


def test_a_big_low_confidence_decision_is_not_buried():
    def row(i, tier, count):
        return {
            "id": f"r{i}",
            "label": f"r{i}",
            "tier": tier,
            "count": count,
            "type": "group",
        }

    rows = [row(i, "high", 3) for i in range(6)] + [row(9, "low", 5644)]
    glance.order_rows(rows)
    assert rows[-1]["id"] == "r9"  # tier order keeps it with the Low decisions ...
    big = glance.biggest(rows, 8000)  # ... and the Worklist points to it
    assert big["id"] == "r9" and big["share"] == 71 and big["tier"] == "low"
    assert glance.biggest(rows[-3:], 8000) is None  # already in first view
    small = [row(i, "high", 3) for i in range(6)] + [row(9, "low", 40)]
    assert glance.biggest(small, 100) is None


def test_keeping_a_concept_for_later_has_no_plan_effect():
    controller, widget, _ = happy_path.controller()
    before = {r["op_id"]: r["fingerprint"] for r in controller.rows}
    revision = widget.plan["revision"]
    left = widget.decide["worklist"]["left"]
    controller.handle({"action": "concept_defer", "kind": "glossary_terms"})
    row = next(r for r in _rows(widget) if r["id"] == "defer.glossary_terms")
    assert row["done"] and row["deferred"]["by"]
    assert widget.decide["worklist"]["left"] == left - 1
    assert widget.plan["revision"] == revision
    assert {r["op_id"]: r["fingerprint"] for r in controller.rows} == before
    controller.handle(
        {"action": "concept_defer", "kind": "glossary_terms", "value": False}
    )
    assert not next(r for r in _rows(widget) if r["id"] == "defer.glossary_terms")[
        "done"
    ]
    assert widget.decide["worklist"]["left"] == left


def test_only_concepts_fabric_cannot_receive_yet_become_decisions():
    # Collections, policies and OKRs are kept with no decision; never Worklist rows.
    controller, widget, *_ = _controller()
    kinds = {r["kind"] for r in _rows(widget) if r["type"] == "defer"}
    assert kinds and kinds <= set(glance.CONCEPT_BY_KIND)
    assert not any(
        "Collection" in str(r.get("label")) or "polic" in str(r.get("label")).lower()
        for r in _rows(widget)
    )


def test_glossary_terms_are_shown_per_glossary_with_their_configuration():
    controller, widget, _ = happy_path.controller()
    row = next(r for r in _rows(widget) if r["id"] == "defer.glossary_terms")
    assert [(s["name"], s["count"]) for s in row["sections"]] == [
        ("Business glossary", 8)
    ]
    customer = next(
        c for c in row["sections"][0]["concepts"] if c["name"] == "Customer"
    )
    assert customer["definition"].startswith("A person or company")
    assert (
        customer["status"] == "Approved" and "Abbreviation: CUST" in customer["extra"]
    )
    assert "assets" not in customer  # the concept's own configuration only


def test_a_shared_company_prefix_never_makes_a_match():
    sources = ["contoso-sales", "contoso-finance", "contoso-marketing"]
    names = ["Contoso Sales", "Contoso Finance", "Contoso Supply Chain"]
    ignore = destinations.shared_tokens(sources, names + names)
    assert ignore == {"contoso"}
    domains = [{"id": n, "name": n} for n in names]
    workspaces = [{"id": n, "name": n, "domainId": n, "role": "Admin"} for n in names]
    noisy = destinations.recommend(["contoso-marketing"], domains, workspaces)
    assert noisy["workspace"] is not None  # matched on 'contoso' alone
    clean = destinations.recommend(
        ["contoso-marketing"], domains, workspaces, ignore=ignore
    )
    assert clean["workspace"] is None and clean["domain"] is None
    sales = destinations.recommend(
        ["contoso-sales"], domains, workspaces, ignore=ignore
    )
    assert sales["workspace"]["name"] == "Contoso Sales"
    assert destinations.shared_tokens(sources[:2], names) == frozenset()


def test_a_new_mirror_carries_the_database_description_and_label():
    controller, widget, _ = happy_path.controller()
    ops = {r["op_id"]: r for r in controller.rows}
    mirror = next(
        r
        for r in controller.rows
        if r["kind"] == "create_mirror" and "salesdb" in r["op_id"]
    )
    for op_id in (DB_DESCRIPTION, DB_LABEL):
        op = controller._ctx.ops[op_id]
        assert op["depends_on"] == [mirror["op_id"]]
        assert op["destination"]["item_id"] == {"op": mirror["op_id"]}
    assert ops[DB_DESCRIPTION]["after"] == "The sales system of record."
    row = next(r for r in _rows(widget) if r.get("title") == "SalesDB")
    item = row["items"][0]
    assert item["n"] == "SalesDB" and item["j"] == "mirrored_database"
    outcomes = dict((c, o) for c, o in item["c"])
    assert outcomes["desc"] == outcomes["label"] == outcomes["tag"] == "go"
    travel = {(c, o): n for c, o, n, _ in row["travel"]}
    # Table descriptions stay preserved; they never roll up to the database (AC-26.4).
    assert travel[("desc", "go")] == 1 and travel[("desc", "kept")] == 3


def test_the_mirror_description_is_written_once_the_mirror_exists():
    session, fabric, _ = _session()
    _prepare_sql(session)
    desc = SQL.replace("mirror|", "mirror_description|")
    plan = session.plan()
    op = next(o for o in plan["operations"] if o["op_id"] == desc)
    assert op["after"] == "Sales OLTP database" and op["before"] == ""
    session.approve([SQL, START, desc])
    session.execute()
    session.execute()
    item = session.state.get("tasks", SQL)["result"]["id"]
    assert session.state.get("tasks", desc)["status"] == "applied"
    workspace = op["destination"]["workspace_id"]
    assert fabric.get_item(workspace, item)["description"] == "Sales OLTP database"


def test_the_picker_starts_at_the_recommendation():
    controller, widget, _ = happy_path.controller()
    gid = next(
        r["gid"] for r in _rows(widget) if r["type"] == "dest" and r["label"] == "Sales"
    )
    controller.handle(
        {"action": "dest_pick", "gid": gid, "start": True, "hint": "Sales"}
    )
    pick = widget.dest_pick
    assert pick["rec"]["confidence"] == "high"
    assert [p["n"] for p in pick["where_rec"]] == ["Sales", "Sales", "lh_sales"]
    assert pick["selected"]["from"] == "recommended"
    assert pick["items"]["workspace_id"] == pick["selected"]["workspace"]["id"]
    sandbox = next(w for w in pick["workspaces"] if w["name"] == "Sales Sandbox")
    assert sandbox["writable"] is False and sandbox["role"] == "Viewer"


def test_objects_show_their_curation_and_concepts_their_configuration():
    controller, widget, _ = happy_path.controller()
    controller.handle({"action": "objects", "mode": "objects", "curation": "term"})
    page = widget.objects
    assert page["rows_total"] and all(
        any(c[0] == "term" for c in r["cur"]) for r in page["rows"]
    )
    customers = next(r for r in page["rows"] if r["name"] == "customers")
    assert customers["becomes"]["i"] == "shortcut"
    assert ("term", "later") in {(c[0], c[1]) for c in customers["cur"]}
    controller.handle(
        {"action": "objects", "mode": "concepts", "ckind": "glossary_terms"}
    )
    concepts = widget.objects["rows"]
    assert len(concepts) == 8 and all(
        c["fabric"]["name"] == "Kept for later" for c in concepts
    )
    controller.handle({"action": "concept_defer", "kind": "glossary_terms"})
    controller.handle({"action": "objects", "mode": "concepts", "ckind": ""})
    rows = widget.objects["rows"]
    assert {c["fabric"]["name"] for c in rows if c["kind"] == "glossary_terms"} == {
        "Deferred \u2014 coming later"
    }
    sales = next(c for c in rows if c["name"] == "Sales")
    assert sales["fabric"]["how"] == "exists"


def test_the_detail_starts_with_the_object_and_its_curation():
    controller, widget, _ = happy_path.controller()
    controller.handle(
        {"action": "detail", "op_id": "shortcut|data_map:asset:h-customers"}
    )
    obj = widget.detail["object"]
    assert obj["name"] == "customers" and obj["coll"] == "Sales"
    rows = {c[0]: c for c in obj["curation"]}
    assert rows["term"][2] == ["Customer"] and rows["term"][4] == "later"
    assert rows["desc"][4] == "kept"  # a shortcut has no description in Fabric


def test_agents_read_each_object_with_where_it_lands_and_its_curation():
    from sempy_labs.migration._purview_to_fabric._agent import PurviewToFabricSession

    controller, widget, _ = happy_path.controller()
    gid = next(
        r["gid"] for r in _rows(widget) if r["type"] == "dest" and r["label"] == "Sales"
    )
    controller.handle({"action": "dest_pick", "gid": gid, "start": True})
    controller.handle(
        {"action": "dest_set", "gid": gid, "value": widget.dest_pick["rec"]["value"]}
    )
    agent = PurviewToFabricSession(controller.session)
    rows = {r["name"]: r for r in agent.query("object_map", limit=100)["rows"]}
    db = rows["SalesDB"]
    assert (
        db["becomes"] == "Mirrored database"
        and db["location_path"] == "Sales \u203a Sales"
    )
    assert db["desc_outcome"] == db["label_outcome"] == "go"
    customers = rows["customers"]
    assert customers["location_path"] == "Sales \u203a Sales \u203a lh_sales"
    assert customers["term_outcome"] == "later" and customers["desc_outcome"] == "kept"
    model = agent.read_models()["object_map"]
    assert len(model) == len(rows) and set(model[0]) >= {
        "location_path",
        "curation_json",
    }


def test_the_objects_export_lists_each_object_with_where_it_lands():
    import csv
    import io

    controller, widget, _ = happy_path.controller()
    gid = next(
        r["gid"] for r in _rows(widget) if r["type"] == "dest" and r["label"] == "Sales"
    )
    controller.handle({"action": "dest_pick", "gid": gid, "start": True})
    controller.handle(
        {"action": "dest_set", "gid": gid, "value": widget.dest_pick["rec"]["value"]}
    )
    controller.handle({"action": "export", "view": "objects"})
    assert (
        widget.export["name"] == "purview-to-fabric-objects.csv"
        and widget.export["total"] == 1
    )
    rows = {r["name"]: r for r in csv.DictReader(io.StringIO(widget.export["data"]))}
    assert rows["orders"]["becomes"] == "OneLake shortcut"
    assert rows["orders"]["location_path"] == "Sales \u203a Sales \u203a lh_sales"
    controller.handle({"action": "export"})
    ops = list(csv.DictReader(io.StringIO(widget.export["data"])))
    assert list(ops[0])[:3] == ["source_label", "source", "source_qn"]
