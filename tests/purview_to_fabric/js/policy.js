// Decide as policy (FR-94) and the single policy approve (AC-92.6) in the real widget.
const live = require("./live.js");
(async () => {
  const t = await live();
  const { $, $$, click, errors, W } = t;
  const doc = t.dom.window.document;
  const results = [];
  const out = (ok, what) => { results.push(ok); console.log((ok ? "OK   " : "BUG  ") + what); };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const change = async (n, value) => { if (n.type === "checkbox") n.checked = value; else n.value = value; n.dispatchEvent(new W.Event("change", { bubbles: true })); await wait(400); await t.settle(); await wait(50); await t.settle(); };
  [...doc.querySelectorAll("button")].filter((b) => /Skip tour/.test(b.textContent)).forEach((b) => b.click());

  // AC-94.1: a first visit with no profile adopted opens on Policy, Microsoft default preselected.
  await click($('[data-tab="decide"]'));
  await t.settle();
  const tabs = $$('[data-testid="decide-tabs"] [role="tab"]').map((b) => b.textContent.replace(/\d[\d,]*$/, "").trim());
  out(tabs.slice(0, 3).join("|") === "Policy|What's left|By rule" && tabs.includes("Where it goes") && tabs.includes("All items") && tabs.includes("Rules & views"), "Decide views: " + tabs.join(", "));
  out(!!$('[data-testid="policy-view"]'), "a first visit opens on Policy");
  const adopt = $$('[data-testid="policy-adopt"]').find((b) => /Use Microsoft default/.test(b.textContent));
  out(!!adopt && /primary/.test(adopt.className), "Microsoft default is preselected with one action");
  await click(adopt);
  const strip = () => (($('[data-testid="policy-strip"]') || {}).textContent || "").replace(/\s+/g, " ");
  out(/settled/.test(strip()) && /left for you/.test(strip()), "the simulation strip shows the counts: " + strip().slice(0, 120));
  out(/^Adopted Microsoft default/.test((t.traits.status || {}).message || ""), "adopting is one decision: " + ((t.traits.status || {}).message || "").slice(0, 80));
  const groups = $$('[data-testid^="policy-group-"]').map((g) => g.dataset.testid.replace("policy-group-", ""));
  out(["settle", "decide", "ask", "defer", "hide"].every((g) => groups.includes(g)), "rules grouped by outcome: " + groups.join(", "));

  // A chip edit re-simulates with no write; Save records it (AC-92.8).
  const decisionsBefore = t.sent.filter((m) => m.action === "policy_save").length;
  const toggle = $('[data-pol-enabled="reuse-same-named-domain"]');
  await change(toggle, false);
  out(!!t.sent.find((m) => m.action === "policy_simulate"), "an edit is simulated");
  out(/this draft changes/.test(strip()) && !/simulating/.test(strip()), "the draft's effect is shown: " + strip().slice(0, 160));
  out(t.sent.filter((m) => m.action === "policy_save").length === decisionsBefore, "nothing is saved while editing");
  const save = $('[data-testid="policy-save"]');
  out(!!save && !save.disabled, "Save is offered for the draft");
  await click($("[data-pol-discard]"));
  out(!!$('[data-pol-enabled="reuse-same-named-domain"]').checked && !/this draft changes/.test(strip()), "Discard drops the draft");
  const param = $('[data-pol-param="ask-big-cards"]');
  await change(param, "5");
  await click($('[data-testid="policy-save"]'));
  out(/^Policy saved/.test((t.traits.status || {}).message || ""), "Save records the policy: " + ((t.traits.status || {}).message || "").slice(0, 80));

  // Mappings and Structure are part of the policy.
  await click($('[data-pol-tab="mappings"]'));
  out(!!$('[data-testid="policy-mappings"]') && !!$('[data-pol-concept="glossary_term"]'), "Mappings: concepts and sources");
  await click($('[data-pol-tab="rules"]'));

  // What's left: the Worklist of what no rule settled (AC-94.3).
  await click($('[data-dtab="worklist"]'));
  out(!!$('[data-testid="policy-left-bar"]') && /settled by policy/.test($('[data-testid="policy-left-bar"]').textContent), "What's left says what the policy settled");
  const from = $("[data-pol-rule-from]");
  if (from) {
    await click(from);
    await wait(400); await t.settle();
    out(!!$('[data-testid="policy-view"]') && $$('[data-testid="policy-rule"]').some((r) => /mine/.test(r.textContent)), "Make a rule from this opens a draft rule of mine");
    await click($("[data-pol-discard]"));
  } else {
    out(true, "no open card to make a rule from");
  }

  // By rule: each operation with why, and Make exception (AC-94.4).
  await click($('[data-dtab="byrule"]'));
  const rb = $("[data-pol-byrule]");
  out(!!rb, "By rule lists the rules that apply");
  await click(rb);
  const rows = $$('[data-testid="policy-byrule"] tbody tr');
  out(rows.length > 0 && /Approve automatically|Decide|Ask|Defer|Hide/.test(rows[0].textContent), `its operations, with why (${rows.length})`);

  // Explore: Hidden by policy and Decided by (AC-94.5).
  await click($('[data-dtab="all"]'));
  const modeOps = $('[data-all-mode="ops"]');
  if (modeOps) await click(modeOps);
  out(!!$('[data-testid="chip-policy-hidden"]'), "All items offers Hidden by policy");

  // Run: Approve settled by policy (N), with the digest (AC-92.6).
  await click($('[data-tab="execute"]'));
  const ap = $('[data-testid="approve-policy"]');
  out(!!ap && /Approve settled by policy \(\d+\)/.test(ap.textContent), "Run offers: " + (ap ? ap.textContent.trim() : "nothing"));
  if (ap && !ap.disabled) {
    await click(ap);
    const dlg = $('[data-testid="policy-approve-dialog"]');
    out(!!dlg && !!$('[data-testid="policy-low-on-own"]') && /Set hash/.test(dlg.textContent), "the dialog shows the digest by rule, Low on their own, and the set hash");
    await click($('[data-testid="policy-approve"]'));
    const msg = (t.traits.status || {}).message || "";
    out(/^Approved \d+ operation\(s\) settled by policy/.test(msg), "approved under my identity: " + msg.slice(0, 90));
    const sentA = t.sent.filter((m) => m.action === "policy_approve").pop() || {};
    out(!!sentA.digest, "the exact set shown is sent (its hash)");
  }
  console.log(errors.length ? "ERRORS:\n" + errors.join("\n") : "no errors");
  t.close(); process.exit(results.every(Boolean) && !errors.length ? 0 : 1);
})().catch((e) => { console.log("HARNESS", e.stack); process.exit(1); });
