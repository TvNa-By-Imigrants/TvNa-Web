"use strict";

// --- Bulk: read a .txt of TikTok links, create clips, prepare them in batches ---

const bulkState = { text: "", name: "", timer: null };

function readLinkFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = (e) => resolve(e.target.result);
    reader.onerror = () => reject(new Error(t("bulk.no_file")));
    reader.readAsText(file);
  });
}

function busyBulk(busy) {
  $("check").disabled = busy;
  $("create").disabled = busy;
}

async function runBulk(action) {
  const input = $("link-file");
  const file = input.files && input.files[0];
  if (!file) {
    $("bulk-result").replaceChildren(el("p", { class: "error", text: t("bulk.no_file") }));
    return;
  }
  busyBulk(true);
  $("bulk-result").replaceChildren(el("p", { class: "hint", text: t(action === "check" ? "bulk.checking" : "bulk.creating") }));
  try {
    if (bulkState.name !== file.name || bulkState.text === "") {
      bulkState.text = await readLinkFile(file);
      bulkState.name = file.name;
    }
    const answer = await api("/api/bulk", { text: bulkState.text, action });
    $("bulk-result").replaceChildren(
      el("p", { class: answer.ok ? "ok" : "error",
        text: `${file.name}: ${answer.links} link(s)` }),
      el("pre", { class: "hint", text: answer.output }));
    if (action === "create" && answer.ok) await loadClips(answer.clip_ids);
  } catch (e) {
    $("bulk-result").replaceChildren(el("p", { class: "error", text: t("bulk.failed", { reason: e.message }) }));
  } finally {
    busyBulk(false);
  }
}

async function loadClips(selected = []) {
  let clips;
  try {
    clips = (await api("/api/clips")).clips;
  } catch (e) {
    $("clip-list").replaceChildren(el("p", { class: "error", text: e.message }));
    return;
  }
  const boxes = clips.filter((c) => !c.error).map((c) => el("label", { class: "check" },
    el("input", { type: "checkbox", class: "bulk-check", value: c.clip_id,
      checked: selected.includes(c.clip_id) }),
    ` ${c.clip_id}${Array.isArray(c.places) && !c.places.length ? " · no places yet" : ""}`));
  $("clip-list").replaceChildren(boxes.length
    ? el("div", { class: "checks" }, ...boxes)
    : el("p", { class: "empty", text: t("page.no_clips") }));
}

function selectFirst(count) {
  const boxes = [...document.querySelectorAll(".bulk-check")];
  for (const box of boxes) box.checked = false;
  for (const box of boxes.slice(0, count)) box.checked = true;
}

function selectedClips() {
  return [...document.querySelectorAll(".bulk-check:checked")].map((node) => node.value);
}

function renderProgress(state) {
  const lines = [];
  if (state.running) {
    lines.push(el("p", { class: "hint", text: `${state.stage || ""} (${state.current}/${state.total})` }));
  } else if (state.error) {
    lines.push(el("p", { class: "error", text: t("page.prepare_failed", { reason: state.error }) }));
  } else if (state.output && state.output.length) {
    lines.push(el("p", { class: "ok", text: t("bulk.ready") }),
      el("a", { class: "button-link primary", href: "/", text: t("page.pick") }));
  }
  for (const chunk of state.output || []) lines.push(el("pre", { class: "hint", text: chunk }));
  $("prepare-result").replaceChildren(...lines);
}

async function pollProgress() {
  let state;
  try {
    state = await api("/api/prepare");
  } catch (e) {
    $("prepare-result").replaceChildren(el("p", { class: "error", text: e.message }));
    bulkState.timer = null;
    $("prepare").disabled = false;
    return;
  }
  renderProgress(state);
  if (state.running) {
    bulkState.timer = setTimeout(pollProgress, 2000);
  } else {
    bulkState.timer = null;
    $("prepare").disabled = false;
    await loadClips();
  }
}

async function prepareSelected() {
  if ($("prepare").disabled) return;
  const clips = selectedClips();
  if (!clips.length) {
    $("prepare-result").replaceChildren(el("p", { class: "error", text: t("bulk.bad_ids", { max: 200 }) }));
    return;
  }
  $("prepare").disabled = true;
  try {
    await api("/api/prepare", { clip_ids: clips });
    renderProgress({ running: true, stage: "starting", current: 0, total: 3, output: [], error: null });
    bulkState.timer = setTimeout(pollProgress, 500);
  } catch (e) {
    $("prepare").disabled = false;
    $("prepare-result").replaceChildren(el("p", { class: "error", text: e.message }));
  }
}

async function start() {
  try {
    await loadTexts();
  } catch (e) {
    showAlert(e.message);
    return;
  }
  renderSteps("");
  $("check").addEventListener("click", () => runBulk("check"));
  $("create").addEventListener("click", () => runBulk("create"));
  $("select-batch").addEventListener("click", () => selectFirst(20));
  $("prepare").addEventListener("click", prepareSelected);
  await loadClips();
  try {
    const state = await api("/api/prepare");
    renderProgress(state);
    if (state.running) {
      $("prepare").disabled = true;
      bulkState.timer = setTimeout(pollProgress, 2000);
    }
  } catch { /* a stale run we can't read is not worth blocking the page */ }
  document.querySelector("main").removeAttribute("aria-busy");
}

start();
