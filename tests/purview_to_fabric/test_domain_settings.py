"""Domain settings recommendations (FR-88, TS-69)."""

from sempy_labs.migration._purview_to_fabric._state import MemoryStateStore
from tests.purview_to_fabric import fakes

SALES = "unified_catalog:governance_domain:" + fakes.DOMAIN_SALES
ADMINS = f"domain_admins|{SALES}"
CERTIFIERS = f"domain_certifiers|{SALES}"
LABEL = f"domain_label|{SALES}"
SETTINGS = ("assign_domain_role", "set_domain_certifiers", "set_domain_default_label")


def _session(fabric=None):
    fabric = fabric or fakes.FakeFabric(admin=True)
    session, _ = fakes.make_session(
        store=MemoryStateStore(),
        fabric=fabric,
        fabric_assets=True,
        uc_domains_via_products=True,
    )
    session.connect()
    session.inventory()
    return session, fabric


def _ops(session):
    return {op["op_id"]: op for op in session.plan()["operations"]}


def test_owners_and_stewards_grant_nothing_without_a_decision():
    session, fabric = _session()
    ops = _ops(session)
    for op_id in (ADMINS, CERTIFIERS, LABEL):
        assert ops[op_id]["status"] == "needs_decision"
        assert ops[op_id]["recommendation"]["reason"]
    assert ops[ADMINS]["recommendation"]["confidence"] == "medium"
    assert "gov-sales-admins" in ops[ADMINS]["recommendation"]["reason"]
    session.approve()
    session.execute()
    assert not [w for w in fabric.writes if w[0] in SETTINGS]


def test_an_existing_gov_group_is_preferred_over_people():
    fabric = fakes.FakeFabric(admin=True)
    fabric.groups = [
        {"id": "g-admins", "name": "gov-sales-admins"},
        {"id": "g-stewards", "name": "gov-sales-stewards"},
    ]
    session, _ = _session(fabric)
    ops = _ops(session)
    admins, certifiers = ops[ADMINS], ops[CERTIFIERS]
    assert admins["recommendation"]["confidence"] == "high"
    assert admins["after"]["principals"] == [
        {"id": "g-admins", "type": "Group", "name": "gov-sales-admins"}
    ]
    # No certifiers group: the stewards group comes next.
    assert certifiers["after"]["principals"][0]["id"] == "g-stewards"


def test_an_approved_administrator_setting_runs_and_can_be_undone():
    session, fabric = _session()
    value = _ops(session)[ADMINS]["recommendation"]["value"]
    session.decide(ADMINS, "grant", value)
    session.decide(f"domain|{SALES}", "include", True)
    op = _ops(session)[ADMINS]
    assert op["status"] in ("ready", "blocked")  # waits for its domain if blocked
    session.approve()
    session.execute()
    granted = [w for w in fabric.writes if w[0] == "assign_domain_role"]
    assert granted and granted[0][2] == "Admins"
    assert fabric.domain_roles[(granted[0][1], "Admins")] == {"oid-ana"}
    undo = session.plan_undo([ADMINS])
    kinds = {o["kind"] for o in undo["operations"]}
    assert "remove_domain_role" in kinds


def test_approved_certifiers_are_guided_portal_work_never_written():
    session, fabric = _session()
    value = _ops(session)[CERTIFIERS]["recommendation"]["value"]
    session.decide(CERTIFIERS, "grant", value)
    op = _ops(session)[CERTIFIERS]
    assert op["status"] == "guided" and "Certification" in op["note"]
    session.approve()
    session.execute()
    assert not [w for w in fabric.writes if w[0] == "set_domain_certifiers"]


def test_a_changed_recommendation_needs_a_new_approval():
    session, fabric = _session()
    session.decide(ADMINS, "grant", "grant:someone-else")
    op = _ops(session)[ADMINS]
    assert op["status"] == "needs_decision"
    assert "changed since they were approved" in op["blockers"][-1]


def test_the_default_label_is_recommended_and_degrades_when_unavailable():
    fabric = fakes.FakeFabric(admin=True)
    fabric.domains.append(
        {
            "id": "55555555-2222-0000-0000-000000000001",
            "displayName": "Sales",
            "description": "",
            "parentDomainId": None,
        }
    )
    fabric.default_labels_readable = False
    session, _ = _session(fabric)
    ops = _ops(session)
    label = ops[LABEL]
    assert label["recommendation"]["label"] == "Default label: Confidential"
    assert "AC-25.5" in label["disclosures"][0]
    session.decide(f"domain|{SALES}", "reuse", "55555555-2222-0000-0000-000000000001")
    ops = _ops(session)
    label = ops[LABEL]
    assert label["status"] == "blocked"
    assert "preview" in label["blockers"][0] and "nothing else is blocked" in (
        label["blockers"][0]
    )
    assert ops[ADMINS]["status"] == "needs_decision"  # the rest is unaffected


def test_an_approved_default_label_is_set_after_approval():
    session, fabric = _session()
    value = _ops(session)[LABEL]["recommendation"]["value"]
    session.decide(LABEL, "default_label", value)
    session.approve()
    session.execute()
    writes = [w for w in fabric.writes if w[0] == "set_domain_default_label"]
    assert writes and writes[0][2] == value
