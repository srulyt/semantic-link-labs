"""Policy and profiles (FR-92, FR-93): validation, matching, precedence, the engine's
overlay of derived decisions, the single policy approve, and the NFR-10 budget."""

import os
import time
import tracemalloc
from types import SimpleNamespace

import pytest

from sempy_labs.migration._purview_to_fabric import _policy as policy
from sempy_labs.migration._purview_to_fabric._planning import Decisions
from tests.purview_to_fabric import happy_path as hp


def _rule(**fields):
    base = {"id": "r-one", "title": "A rule", "outcome": "settle", "when": {}}
    base.update(fields)
    return base


def _profile(rules, **fields):
    data = {
        "schema": policy.SCHEMA,
        "id": "test-profile",
        "name": "Test",
        "version": "1.0.0",
        "rules": rules,
    }
    data.update(fields)
    return data


class _Person:
    """The person's own decisions: ``{(subject, aspect): value}``."""

    def __init__(self, values=None):
        self.values = values or {}

    def record(self, subject, aspect):
        if (subject, aspect) not in self.values:
            return None
        return {"destination": {"value": self.values[(subject, aspect)]}}

    def get(self, subject, aspect, default=None):
        return self.values.get((subject, aspect), default)


def _ctx(assets=None):
    planner = SimpleNamespace(assets=assets or {}, by_key=assets or {})
    return policy.FactContext(planner, labels=[], now=0)


def _op(op_id, kind="create_domain", **fields):
    op = {
        "op_id": op_id,
        "kind": kind,
        "status": "ready",
        "included": True,
        "depends_on": [],
        "source_keys": [],
        "choices": [],
        "choice_aspect": None,
    }
    op.update(fields)
    return op


def _evaluate(rules, ops, person=None, mine=None):
    profile = policy.validate(_profile(rules))
    value = {"profile": None, "edits": {}, "user_rules": mine or [], "mappings": {}}
    compiled = policy.Policy(value, profile=profile)
    return policy.evaluate(compiled, ops, _ctx(), person or _Person())


# -- profiles ---------------------------------------------------------------------------
def test_shipped_profiles_validate_and_defer_data_products():
    """AC-92.15, AC-92.20: every shipped profile validates and defers data products."""

    found = policy.profiles()
    assert found[0]["id"] == "microsoft-default"
    for summary in found:
        profile = policy.get_profile(summary["id"])
        rules = [r for r in profile["rules"] if r["enabled"]]
        products = [
            r
            for r in rules
            if r["when"].get("concept") == "data_product"
            or "data_product" in (r["when"].get("concept") or [])
        ]
        assert products and all(r["outcome"] == "defer" for r in products)
        assert profile["mappings"]["concepts"]["data_product"]["to"] == "defer"


def test_shipped_profiles_never_settle_grants_or_default_labels():
    """FR-88, AC-92.17: a domain admin grant, a default label and certifiers are never
    settled by a shipped profile."""

    for summary in policy.profiles():
        for rule in policy.get_profile(summary["id"])["rules"]:
            types = rule["when"].get("type")
            types = types if isinstance(types, list) else [types]
            if set(types) & {
                "domain_admins",
                "domain_default_label",
                "domain_certifiers",
            }:
                assert rule["outcome"] != "settle", rule["id"]


def test_invalid_profile_lists_every_reason():
    """AC-92.3, AC-92.15: unknown facts, operators (no regex), actions and placeholders,
    a bad version and a deciding rule on status are all named; nothing is adopted."""

    with pytest.raises(policy.PolicyError) as caught:
        policy.validate(
            _profile(
                [
                    _rule(id="a-1", when={"colour": "red"}),
                    _rule(id="a-2", when={"name": {"regex": "^tmp"}}),
                    _rule(id="a-3", then={"launch": True}),
                    _rule(id="a-4", then={"destination": {"workspace": "ws-{planet}"}}),
                    _rule(
                        id="a-5",
                        when={"status": "ready"},
                        then={"accept": "recommendation"},
                    ),
                ],
                version="1.0",
            )
        )
    text = "; ".join(caught.value.reasons)
    for expected in (
        "unknown fact 'colour'",
        "regular expressions are not supported",
        "unknown action(s) launch",
        "unknown placeholder {planet}",
        "cannot match on 'status'",
        "'version' is MAJOR.MINOR.PATCH",
    ):
        assert expected in text


def test_profile_size_limit():
    with pytest.raises(policy.PolicyError, match="at most 256 KB"):
        policy.parse("x" * (policy.MAX_PROFILE_BYTES + 1))


def test_export_and_import_round_trip():
    """AC-92.15: an export holds the policy only and imports as the person's rules."""

    compiled = policy.Policy(policy.adopt("microsoft-default"))
    text = policy.export(compiled, name="Contoso")
    assert "tenant" not in text.casefold()
    value = policy.import_profile(text)
    assert value["imported"]["name"] == "Contoso"
    assert len(value["user_rules"]) == len(compiled.rules)
    policy.validate_policy(value)


# -- matching -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "spec",
    [True, False, "x", ["x"], {"not": True}, {"not": "x"}, {"min": 1}, {"glob": "*"}],
)
def test_unknown_fact_never_matches(spec):
    """AC-92.11: an unknown fact holds no condition, a negation included."""

    rule = policy._effective(
        policy.validate_rule(_rule(when={"curated": spec})), "profile", 0, {}
    )
    assert not policy.matches(rule, {"curated": None})


def test_operators():
    rule = policy._effective(
        policy.validate_rule(
            _rule(
                when={
                    "name": {"tokens": ["tmp", "scratch"]},
                    "collection_path": {"glob": "sales/*"},
                    "age_days": {"min": 30, "max": 90},
                }
            )
        ),
        "profile",
        0,
        {},
    )
    good = {"name": "orders_tmp_2024", "collection_path": "Sales/EU", "age_days": 45}
    assert policy.matches(rule, good)
    assert not policy.matches(rule, dict(good, name="temporal"))
    assert not policy.matches(rule, dict(good, age_days=120))
    assert not policy.matches(rule, dict(good, collection_path="Finance/EU"))


# -- precedence ---------------------------------------------------------------------------
def _reuse_op():
    return _op(
        "domain|d1",
        choice_aspect="reuse",
        choices=[
            {"value": "f1", "label": "Reuse existing domain 'Sales' (f1)"},
            {"value": "defer", "label": "Keep preserved (defer)"},
        ],
    )


def test_person_decision_is_an_exception():
    """AC-92.4 (1): the person's own decision on the aspect wins; the rule leaves it."""

    rules = [_rule(when={"type": "domain"}, then={"accept": "recommendation"})]
    ev = _evaluate(rules, [_reuse_op()], _Person({("domain|d1", "reuse"): "defer"}))
    assert ev.overlay == {}
    assert ev.stats["r-one"]["exceptions"] == 1
    ev = _evaluate(rules, [_reuse_op()])
    assert ev.overlay[("domain|d1", "reuse")]["destination"]["value"] == "f1"
    assert ev.outcomes["domain|d1"]["outcome"] == "settle"


def test_my_rule_beats_profile_rule_and_conflicts_are_reported():
    """AC-92.4: the person's rules first; same rank, different values: the earlier
    applies and the conflict is listed."""

    op = _reuse_op()
    profile_rule = _rule(
        id="p-reuse", when={"type": "domain"}, then={"accept": "recommendation"}
    )
    mine = [
        _rule(
            id="m-defer", when={"type": "domain"}, then={"choice": {"value": "defer"}}
        )
    ]
    ev = _evaluate([profile_rule], [op], mine=mine)
    assert ev.overlay[("domain|d1", "reuse")]["destination"]["value"] == "defer"
    assert (
        ev.overlay[("domain|d1", "reuse")]["provenance"]["policy"]["rule"] == "m-defer"
    )
    twins = [
        _rule(id="first", when={"type": "domain"}, then={"choice": {"value": "f1"}}),
        _rule(
            id="second", when={"type": "domain"}, then={"choice": {"value": "defer"}}
        ),
    ]
    ev = _evaluate(twins, [op])
    assert ev.overlay[("domain|d1", "reuse")]["destination"]["value"] == "f1"
    assert ev.conflicts == [
        {"subject": "domain|d1", "aspect": "reuse", "kept": "first", "rule": "second"}
    ]


def test_priority_then_specificity():
    op = _reuse_op()
    rules = [
        _rule(
            id="broad",
            priority=1,
            when={"type": "domain"},
            then={"choice": {"value": "defer"}},
        ),
        _rule(
            id="narrow",
            priority=1,
            when={"type": "domain", "aspect": "reuse"},
            then={"choice": {"value": "f1"}},
        ),
    ]
    ev = _evaluate(rules, [op])
    assert (
        ev.overlay[("domain|d1", "reuse")]["provenance"]["policy"]["rule"] == "narrow"
    )
    rules[0]["priority"] = 5
    ev = _evaluate(rules, [op])
    assert ev.overlay[("domain|d1", "reuse")]["provenance"]["policy"]["rule"] == "broad"


def test_safety_ask_beats_settle_from_any_layer():
    """AC-92.4: a safety ask beats a settle, even from the person's own rules; a plain
    ask from the profile does not beat the person's settle."""

    op = _op("domain|d1")
    ask = _rule(id="hc", outcome="ask", safety=True, when={"type": "domain"})
    settle = [_rule(id="mine", when={"type": "domain"})]
    assert _evaluate([ask], [op], mine=settle).outcomes["domain|d1"]["outcome"] == "ask"
    plain = _rule(id="plain", outcome="ask", when={"type": "domain"})
    assert (
        _evaluate([plain], [op], mine=settle).outcomes["domain|d1"]["outcome"]
        == "settle"
    )


def test_settled_needs_dependencies_and_adds_ready_ones():
    """AC-92.6: a settled op whose ready dependency no rule asks about brings it along
    (counted); an ask dependency keeps it from being settled."""

    ops = [
        _op("ws", kind="create_workspace"),
        _op("sc", kind="create_shortcut", depends_on=["ws"]),
    ]
    rules = [_rule(id="sc-rule", when={"type": "shortcut"})]
    ev = _evaluate(rules, ops)
    policy.annotate(ops, ev, _Person())
    digest = policy.settled_digest(ops)
    assert digest["op_ids"] == ["sc", "ws"] and digest["dependencies"] == 1
    rules.append(_rule(id="ask-ws", outcome="ask", when={"type": "workspace"}))
    ev = _evaluate(rules, ops)
    policy.annotate(ops, ev, _Person())
    assert not ops[1]["policy"]["settled"]
    assert "waits for" in ops[1]["policy"]["waiting"]
    assert policy.settled_digest(ops)["count"] == 0


def test_facts_of_several_sources_combine():
    """A mirrored database is empty only when all its tables are."""

    assets = {
        "a": {"object_key": "a", "payload": {"attributes": {"tableRows": 0}}},
        "b": {"object_key": "b", "payload": {"attributes": {"tableRows": 12}}},
    }
    ctx = _ctx(assets)
    ctx.need = frozenset(policy.FACTS)
    facts = policy.op_facts(_op("m", kind="create_mirror", source_keys=["a", "b"]), ctx)
    assert facts["empty"] is False
    one = policy.op_facts(_op("one", kind="create_mirror", source_keys=["a"]), ctx)
    assert one["empty"] is True


def test_hide_rule_records_review_with_source_hashes():
    op = _op("sc", kind="create_shortcut", source_hashes=["h1"])
    ev = _evaluate([_rule(outcome="hide", when={"type": "shortcut"})], [op])
    value = ev.overlay[("sc", "review")]["destination"]["value"]
    assert value["status"] == "excluded" and value["by_policy"] == "r-one"
    assert value["source_hashes"] == ["h1"]


# -- the engine ----------------------------------------------------------------------------
def _settled(plan):
    return [
        o["op_id"] for o in plan["operations"] if (o.get("policy") or {}).get("settled")
    ]


def test_no_policy_plans_as_before():
    """AC-92.1: with no profile adopted nothing changes."""

    ctl, _, _ = hp.controller()
    plan = ctl.session.plan()
    assert not any("policy" in op for op in plan["operations"])
    assert ctl.session.policy() is None
    assert ctl.session.policy_summary()["adopted"] is False


def test_adopt_default_profile_decides_and_explains():
    """AC-92.4, AC-92.9: rules decide (virtual records with provenance), the plan's
    operations say which rule decided them, and the policy is one decision."""

    ctl, _, _ = hp.controller()
    session = ctl.session
    before = session.plan()
    plan = session.adopt_profile("microsoft-default")
    reuse = next(op for op in plan["operations"] if op["kind"] == "reuse_domain")
    assert reuse["policy"]["rule"] == "reuse-same-named-domain"
    assert reuse["policy"]["settled"] is True
    assert reuse["policy"]["profile"] == "microsoft-default@1.0.0"
    record = Decisions(session.state).record(reuse["op_id"], "reuse")
    assert record["virtual"] and record["provenance"]["policy"]["rule"] == (
        "reuse-same-named-domain"
    )
    # The person's own decisions hold no derived record.
    assert (
        Decisions(session.state, policy=False).record(reuse["op_id"], "reuse") is None
    )
    policies = [
        d for d in session.state.records("decisions") if d["choice"] == policy.ASPECT
    ]
    assert len(policies) == 1
    assert len(before["operations"]) <= len(plan["operations"]) + 2
    summary = session.policy_summary()
    counts = summary["counts"]
    assert sum(v for k, v in counts.items() if k != "hidden_by_policy") == len(
        plan["operations"]
    )
    ev = session.policy_evaluation()
    assert "concept|glossary_term" in ev.concepts
    assert any(c["id"] == "classic-glossary" for c in summary["checks"])


def test_make_exception_and_reset_to_policy():
    ctl, _, _ = hp.controller()
    session = ctl.session
    plan = session.adopt_profile("microsoft-default")
    reuse = next(op for op in plan["operations"] if op["kind"] == "reuse_domain")
    plan = session.make_exception(reuse["op_id"], "reuse", "defer")
    op = next(o for o in plan["operations"] if o["op_id"] == reuse["op_id"])
    assert op["status"] == "deferred" and op.get("policy") is None
    plan = session.reset_to_policy(reuse["op_id"], "reuse")
    op = next(o for o in plan["operations"] if o["op_id"] == reuse["op_id"])
    assert op["kind"] == "reuse_domain" and op["policy"]["settled"]
    plan = session.make_exception(reuse["op_id"])
    op = next(o for o in plan["operations"] if o["op_id"] == reuse["op_id"])
    assert op["policy"]["exception"] == "mine" and not op["policy"]["settled"]


def test_approve_settled_exact_set():
    """AC-92.6: the single approve covers the shown set exactly; a different set is
    refused; the approval records the rules."""

    from sempy_labs.migration._purview_to_fabric._engine import MigrationBlockedError

    ctl, _, _ = hp.controller()
    session = ctl.session
    plan = session.adopt_profile("microsoft-default")
    digest = session.settled_by_policy(plan)
    assert digest["count"] >= 1
    with pytest.raises(MigrationBlockedError, match="changed since"):
        session.approve_settled(plan, expected_digest="other")
    result = session.approve_settled(plan, expected_digest=digest["digest"])
    assert sorted(result["operations"]) == digest["op_ids"]
    assert result["policy"]["by_rule"]


def test_policy_edit_voids_only_changed_approvals():
    """AC-92.12: switching a rule off changes the effective value of its operations only,
    so only their approvals stop applying."""

    ctl, _, _ = hp.controller()
    session = ctl.session
    plan = session.adopt_profile("microsoft-default")
    ready = [o for o in plan["operations"] if o["status"] == "ready"]
    session.approve(op_ids=[o["op_id"] for o in ready], plan=plan)
    value = session.policy_value()
    value["edits"] = {"reuse-same-named-domain": {"enabled": False}}
    plan = session.save_policy(value)
    approved = plan["approved"]
    current = {o["op_id"]: o["fingerprint"] for o in plan["operations"]}

    def valid(op_id):
        return approved.get(op_id) is not None and approved.get(op_id) == current.get(
            op_id
        )

    reuse = next(o for o in ready if o["kind"] == "reuse_domain")
    assert not valid(reuse["op_id"])
    others = [o["op_id"] for o in ready if o["kind"] != "reuse_domain"]
    assert others and all(valid(op_id) for op_id in others)


def test_simulation_writes_nothing():
    """AC-92.8: a draft is evaluated with no write and no change to the plan."""

    ctl, _, _ = hp.controller()
    session = ctl.session
    session.plan()
    records = len(session.state.records("decisions"))
    result = session.simulate_policy(policy.adopt("microsoft-default"))
    assert len(session.state.records("decisions")) == records
    assert result["counts"]["settled"] >= 1
    assert result["diff"]["decisions"] >= 1
    assert session.policy() is None


def test_hidden_work_is_intentionally_excluded_in_the_closeout():
    """AC-92.10: a review-hidden operation is counted as intentionally excluded."""

    from sempy_labs.migration._purview_to_fabric import _closeout as closeout

    op = {"op_id": "x", "status": "ready", "included": True}
    op["review_hidden"] = {"status": "excluded", "rule": "hide-system-objects"}
    outcome, note = closeout._op_outcome(op, None, {}, [])
    assert outcome == closeout.EXCLUDED and "hide-system-objects" in note


def test_capability_deferral_resurfaces_only_when_available(monkeypatch):
    """AC-93.4: a deferral that waits for a capability resurfaces when the shipped list
    marks it available, and stays deferred."""

    from sempy_labs.migration._purview_to_fabric import _queues as queues

    review = {"status": "deferred", "until": "capability:fabric_glossary"}
    assert not queues.capability_ready(review)
    monkeypatch.setitem(policy.CAPABILITIES, "fabric_glossary", True)
    assert queues.capability_ready(review)


# -- NFR-10 ---------------------------------------------------------------------------------
def _synthetic(n):
    kinds = [
        ("create_shortcut", None),
        ("set_item_description", None),
        ("create_mirror", None),
        ("create_domain", "reuse"),
        ("apply_item_tags", None),
    ]
    assets, ops = {}, []
    for i in range(n):
        key = f"data_map:asset:{i}"
        assets[key] = {
            "object_key": key,
            "object_type": "asset",
            "name": f"orders_{i}" if i % 7 else f"tmp_orders_{i}",
            "qualified_name": f"https://acct{i % 40}.dfs.core.windows.net/c{i % 9}/f{i}",
            "source_type": "azure_datalake_gen2_path",
            "payload": {
                "status": "ACTIVE",
                "updateTime": 1_600_000_000_000,
                "attributes": {},
            },
        }
        kind, aspect = kinds[i % len(kinds)]
        ops.append(
            _op(
                f"op|{i}",
                kind=kind,
                source_keys=[key],
                choice_aspect=aspect,
                destination_group=f"collection|@c{i % 30}|*",
                before=(
                    {"description": None} if kind == "set_item_description" else None
                ),
            )
        )
    planner = SimpleNamespace(
        assets=assets,
        by_key=assets,
        collection_name=lambda c: c,
        _asset_domains=lambda k: [],
    )
    return planner, ops


def _speed() -> float:
    """How much slower this machine runs plain Python than the reference (1.0 = a
    current workstation core, where the CPU loop below takes 0.5 s)."""

    started = time.perf_counter()
    sum(i * i for i in range(10**7))
    return max(1.0, (time.perf_counter() - started) / 0.5)


def _evaluate_synthetic(n):
    planner, ops = _synthetic(n)
    compiled = policy.Policy(policy.adopt("microsoft-default"))
    best, ev = None, None
    for _ in range(2):
        ctx = policy.FactContext(
            planner, labels=[], curation=lambda op: {"curated": True}
        )
        started = time.perf_counter()
        ev = policy.evaluate(compiled, ops, ctx, _Person())
        elapsed = time.perf_counter() - started
        best = elapsed if best is None else min(best, elapsed)
    return planner, ops, compiled, ev, best


def test_evaluation_budget_10k():
    """NFR-10, scaled: 10k operations evaluate within a tenth of the 100k budget."""

    _, _, _, ev, elapsed = _evaluate_synthetic(10_000)
    assert len(ev.outcomes) > 10_000 // 3
    assert elapsed < 0.3 * _speed() * 1.5


@pytest.mark.scale
@pytest.mark.skipif(
    os.environ.get("P2F_SCALE") != "1", reason="opt-in: set P2F_SCALE=1"
)
def test_evaluation_budget_100k():
    """NFR-10, AC-92.13: 100,000 operations in at most 3 s on a reference core (scaled
    by this machine's measured speed) and at most 200 MB more memory."""

    planner, ops, compiled, ev, elapsed = _evaluate_synthetic(100_000)
    speed = _speed()
    print(f"100k evaluation: {elapsed:.2f}s on this machine (speed factor {speed:.2f})")
    assert elapsed <= 3.0 * speed
    ctx = policy.FactContext(planner, labels=[], curation=lambda op: {"curated": True})
    tracemalloc.start()
    policy.evaluate(compiled, ops, ctx, _Person())
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"100k peak memory: {peak / 1e6:.0f} MB")
    assert peak <= 200 * 1024 * 1024
