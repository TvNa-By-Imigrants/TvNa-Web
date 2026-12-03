"use strict";

// --- Step 4, Publish (stage 6): build the website's final_dataset.json ---

async function loadSummary() {
  const box = $("publish-summary");
  try {
    const s = await api("/api/publish");
    $("build").disabled = s.ready === 0;
    box.replaceChildren(
      el("span", { text: t("publish.ready_summary", { count: s.ready }) }),
      el("span", { text: ` ${t("publish.need_summary", { count: s.need_photos })}` }),
      el("span", { class: "hint", text: ` ${t("publish.clips", { count: s.clips })} `
        + `${t("publish.current", { count: s.current })} · ${s.output}` })
    );
  } catch (e) {
    box.replaceChildren(el("span", { class: "error", text: e.message }));
  }
}

async function buildDataset() {
  if ($("build").disabled) return;
  $("build").disabled = true;
  const box = $("publish-result");
  box.replaceChildren(el("p", { class: "hint", text: t("publish.building") }));
  try {
    const answer = await api("/api/publish", {});
    box.replaceChildren(
      el("p", { class: answer.built ? "ok" : "notice", text: answer.built
        ? t("publish.build_ok") : t("publish.not_built") }),
      answer.warnings.length
        ? el("ul", { class: "problems" }, ...answer.warnings.map((w) => el("li", { text: w })))
        : el("p", { class: "ok", text: t("publish.no_warnings") })
    );
    await loadSummary();
  } catch (e) {
    box.replaceChildren(el("p", { class: "error", role: "alert",
      text: t("publish.build_failed", { reason: e.message }) }));
    $("build").disabled = false;
  }
}

async function start() {
  try {
    await loadTexts();
  } catch (e) {
    showAlert(e.message);
    return;
  }
  renderSteps("publish");
  $("build").addEventListener("click", buildDataset);
  await loadSummary();
  document.querySelector("main").removeAttribute("aria-busy");
}

start();
