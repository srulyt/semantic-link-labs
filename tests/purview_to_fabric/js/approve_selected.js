// Approve a subset (AC-46): tick ready operations and approve only those, for a small run.
const live = require("./live.js");
(async () => {
  const t = await live();
  const { $, $$, click, errors } = t;
  const doc = t.dom.window.document;
  const results = [];
  const out = (ok, what) => { results.push(ok); console.log((ok ? "OK   " : "BUG  ") + what); };
  [...doc.querySelectorAll("button")].filter((b) => /Skip tour/.test(b.textContent)).forEach((b) => b.click());
  await click($('[data-tab="execute"]'));
  const picks = $$('[data-testid="ready-pick"]');
  out(picks.length >= 2 && !!$('[data-testid="approve-selected"][disabled]'), `each ready operation can be ticked (${picks.length}); Approve selected waits for a tick`);
  await click(picks[0]);
  const btn = $('[data-testid="approve-selected"]');
  out(!!btn && !btn.disabled && /Approve 1 selected/.test(btn.textContent), "one ticked: " + (btn ? btn.textContent.trim() : ""));
  await click(btn);
  const sent = t.sent.filter((m) => m.action === "approve").pop() || {};
  out((sent.op_ids || []).length === 1 && sent.fingerprints && sent.with_dependencies, "only the ticked operation is sent, with the fingerprint shown");
  const status = (t.traits.status || {}).message || "";
  out(/^Approved 1 operation/.test(status), "exactly it is approved: " + status.slice(0, 90));
  const cards = (($(".slls-p2f-cards") || {}).textContent || "").replace(/\s+/g, "");
  out(/Approved1/.test(cards) && /Readytoapprove1/.test(cards), "one approved, the other still only ready: " + cards.slice(0, 60));
  await click($('[data-testid="ready-pick-page"]'));
  out(/Approve \d+ selected/.test(($('[data-testid="approve-selected"]') || {}).textContent || ""), "select this page ticks what is shown");
  console.log(errors.length ? "ERRORS:\n" + errors.join("\n") : "no errors");
  t.close(); process.exit(results.every(Boolean) && !errors.length ? 0 : 1);
})().catch((e) => { console.log("HARNESS", e.stack); process.exit(1); });
