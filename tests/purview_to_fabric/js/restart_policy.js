// Fabric round 13: after a kernel restart with a policy adopted, Decide shows the saved
// plan with its policy, without a Build plan click and without signing in to Purview.
const live = require("./live.js");
(async () => {
  const t = await live();
  const { $, $$, click, errors } = t;
  const doc = t.dom.window.document;
  const results = [];
  const out = (ok, what) => { results.push(ok); console.log((ok ? "OK   " : "BUG  ") + what); };
  [...doc.querySelectorAll("button")].filter((b) => /Skip tour/.test(b.textContent)).forEach((b) => b.click());
  await click($('[data-tab="decide"]'));
  await t.settle(); await new Promise((r) => setTimeout(r, 300)); await t.settle();
  out(!$("[data-plan]") || !/Build plan/.test(($("[data-plan]") || {}).textContent || ""), "no Build plan click is needed");
  const tabs = $$('[data-testid="decide-tabs"] [role="tab"]').map((b) => b.textContent.replace(/\d[\d,]*$/, "").trim());
  out(tabs.includes("Policy") && tabs.includes("What's left"), "the Policy tabs are shown: " + tabs.join(", "));
  out(/saved plan revision/.test((t.traits.status || {}).message || ""), "the saved revision is shown: " + ((t.traits.status || {}).message || "").slice(0, 80));
  out(!t.sent.some((m) => m.action === "plan" && !m.saved), "nothing is planned again");
  await click($('[data-dtab="worklist"]'));
  const lead = ($('[data-testid="policy-decisions-left"]') || {}).textContent || "";
  out(/\d+ decisions? left/.test(lead), "What's left shows the decisions left: " + lead.trim());
  console.log(errors.length ? "ERRORS:\n" + errors.join("\n") : "no errors");
  t.close(); process.exit(results.every(Boolean) && !errors.length ? 0 : 1);
})().catch((e) => { console.log("HARNESS", e.stack); process.exit(1); });
