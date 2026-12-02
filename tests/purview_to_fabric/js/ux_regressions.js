// UX regressions found in a real-Fabric pass (tour, '/', saved views, Undo, density,
// explore cells), checked against the real widget and controller.
const live = require("./live.js");
(async () => {
  const t = await live();
  const { $, $$, click, key, type, errors, W } = t;
  const doc = t.dom.window.document;
  const results = [];
  const out = (ok, what) => { results.push(ok); console.log((ok ? "OK   " : "BUG  ") + what); };
  const plain = () => $(".slls-p2f-hint") || $(".slls-p2f-card");
  // 1. Tour: Esc with focus elsewhere in the tool, a click outside it, and a tab switch close it.
  out(!!$(".ui-tour"), "tour shown on first Home draw");
  await click(plain());
  out(doc.activeElement === t.el.querySelector(".slls-p2f"), "#2 a click on plain text focuses the tool (not the page body)");
  out(!$(".ui-tour"), "#1 a click outside the tour card closes it");
  await click($("[data-palette]")); const tourCmd = [...doc.querySelectorAll(".ui-pal-list li")].find((li) => /quick tour/.test(li.textContent)); await click(tourCmd);
  out(!!$(".ui-tour"), "the tour can be restarted from the command palette");
  await key(doc.activeElement === doc.body ? t.el.querySelector(".slls-p2f") : doc.activeElement, "Escape");
  out(!$(".ui-tour"), "#1 Esc closes the tour");
  await click($("[data-palette]")); await click([...doc.querySelectorAll(".ui-pal-list li")].find((li) => /quick tour/.test(li.textContent)));
  await click($('[data-tab="decide"]'));
  out(!$(".ui-tour"), "#1 switching tabs closes the tour");
  // 2. "/" focuses the Decide search box and is not typed.
  await click($(".slls-p2f-rail .slls-p2f-railhead") || plain());
  const e2 = await key(doc.activeElement, "/");
  out(doc.activeElement === $("[data-decide-search]") && e2.defaultPrevented, "#2 '/' focuses Decide search and is not typed");
  await click($("[data-queue]"));
  const e3 = await key(doc.activeElement, "/");
  out(doc.activeElement === $("[data-decide-search]"), "#2 '/' after clicking a queue button");
  // 3. Saved views.
  await type($("[data-view-name]"), "P1 view"); await click($("[data-view-save]"));
  await type($("[data-view-name]"), "p1 VIEW "); await click($("[data-view-save]"));
  out($$("[data-view-open]").length === 1 && /Updated the view/.test(t.traits.status.message), "#3 saving an existing name updates it");
  await type($("[data-view-name]"), "FinalCheck view");
  t.apply({ status: { message: "a message arrives while typing", kind: "info" } }); await t.settle();
  out($("[data-view-name]").value === "FinalCheck view" && doc.activeElement === $("[data-view-name]"), "#3 typed text and focus survive a redraw");
  await click($("[data-view-save]"));
  out($$("[data-view-open]").length === 2 && $("[data-view-name]").value === "", "#3 a new name adds a row and clears the box (" + $$("[data-view-open]").map((b) => b.textContent).join(", ") + ")");
  await click($("[data-view-save]"));
  out(/Name the view first/.test(t.traits.status.message), "#3 an empty name says so");
  // 4. Defer then Undo.
  const hidden = () => Number((($('[data-queue="hidden"] .n') || {}).textContent || "0").replace(/\D/g, ""));
  await click($('[data-queue="needs"]'));
  const h0 = hidden();
  await click($("[data-group-toggle]")); await click($("[data-sub-expand]")); await click($("[data-detail]"));
  await click($("[data-detail-defer]"));
  const h1 = hidden(), msg1 = t.traits.status.message;
  await click($(".ui-toast-undo"));
  const h2 = hidden();
  out(h1 > h0 && h2 === h0, `#4 Defer then Undo: hidden ${h0} -> ${h1} -> ${h2}`);
  out(h1 - h0 === 1 || /wait for them are held/.test(msg1), "#4 the status explains work held with it: " + msg1);
  // 7. density
  const rootEl = t.el.querySelector(".slls-p2f");
  await click($("[data-density-toggle]")); const d1 = rootEl.getAttribute("data-density");
  await click($("[data-density-toggle]")); const d2 = rootEl.getAttribute("data-density");
  out(d1 !== d2, `#7 density toggles both ways (${d1} -> ${d2})`);
  await click($('[data-tab="inventory"]'));
  const cell = $("[data-drill-queue]") || $("[data-explore-path]");
  out(cell && cell.tagName === "BUTTON", "#7 explore cells are buttons");
  if ($("[data-explore-path]")) { await click($("[data-explore-path]")); }
  const dc = $("[data-drill-queue]");
  out(dc && /in /.test(dc.getAttribute("aria-label") || ""), "#7 drill cell accessible name: " + (dc && dc.getAttribute("aria-label")));
  console.log(errors.length ? "ERRORS:\n" + errors.join("\n") : "no errors");
  t.close(); process.exit(results.every(Boolean) && !errors.length ? 0 : 1);
})().catch((e) => { console.log("HARNESS", e.stack); process.exit(1); });
