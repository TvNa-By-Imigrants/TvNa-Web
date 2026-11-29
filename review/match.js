"use strict";

// --- Step 2, Match (stage 5c): give verified places a place_id ---

const MGROUPS = ["matched", "new", "unclear", "unknown_id", "waiting"];

const state = { range: { from: null, to: null }, busy: false };

function setBusy(busy) {
  state.busy = busy;
  $("preview").disabled = busy;
}

async function runMatch(apply) {
  if (state.busy) return;
  const report = $("report");
  setBusy(true);
  report.hidden = false;
  report.replaceChildren(el("p", { class: "hint", text: t("page.match_running") }));
  let result;
  try {
    result = await api("/api/match", { from: state.range.from, to: state.range.to, apply: Boolean(apply) });
  } catch (e) {
    setBusy(false);
    report.replaceChildren(el("p", { class: "error", role: "alert", text: t("page.match_failed", { reason: e.message }) }),
      el("div", { class: "row match-foot" }, matchAgainButton()));
    return;
  }
  setBusy(false);  // let the decision buttons be enabled before we render them
  renderMatch(result);
}

function matchAgainButton() {
  return el("button", { type: "button", class: "small", disabled: state.busy, text: t("page.match_again"), onclick: () => runMatch(false) });
}

function suggestionCard(entry, s) {
  const photos = s.photos === null ? t("page.same_photos_bad") : t("page.same_photos", { count: s.photos });
  const link = typeof s.google_maps_url === "string" && s.google_maps_url.startsWith("https://") ? s.google_maps_url : null;
  return el("li", { class: "same" },
    el("p", {}, el("strong", { text: s.place_name || t("page.no_name") }), ` ${s.place_id}`),
    el("p", { class: "hint" }, `${s.area || ""} · ${photos}`,
      s.place_id ? el("button", {
        type: "button", class: "small match-item-action",
        text: t("page.photos"), onclick: () => openPhotoModal(s.place_id)
      }) : null,
      link ? el("a", { class: "aside-link", href: link, target: "_blank", rel: "noopener noreferrer", text: t("page.same_open") }) : null),
    el("button", { type: "button", class: "small primary", disabled: state.busy,
      text: t("page.match_use_id", { place_id: s.place_id }), onclick: () => choosePlaceId(entry, s.place_id) }));
}

async function findExisting(entry, box) {
  box.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
  const query = new URLSearchParams();
  if (entry.place_name) query.append("q", entry.place_name);
  try {
    const found = (await api(`/api/places?${query}`)).places;
    box.replaceChildren(found.length
      ? el("ul", { class: "same-list" }, ...found.map((s) => suggestionCard(entry, s)))
      : el("p", { class: "empty", text: t("page.same_none") }));
  } catch (e) {
    box.replaceChildren(el("p", { class: "error", text: t("page.same_failed", { reason: e.message }) }));
  }
}

function decideRow(entry) {
  const search = el("div", { class: "search-box" });
  const openSearch = el("button", { type: "button", class: "small", disabled: state.busy,
    text: t("page.match_find_existing"), onclick: () => findExisting(entry, search) });
  return el("div", { class: "decide" },
    el("div", { class: "row" },
      el("button", { type: "button", class: "small", disabled: state.busy,
        text: t("page.match_is_new"), onclick: () => choosePlaceId(entry, "new") }),
      openSearch),
    search);
}

function unclearCard(entry) {
  const suggestions = Array.isArray(entry.suggestions) ? entry.suggestions : [];
  return el("li", { class: "match-item unclear" },
    el("p", {}, el("strong", { text: `${entry.clip_id} ${entry.number}. ${entry.place_name || t("page.no_name")}` })),
    el("p", { class: "hint", text: entry.text }),
    suggestions.length
      ? el("ul", { class: "same-list" }, ...suggestions.map((s) => suggestionCard(entry, s)))
      : el("p", { class: "hint", text: t("page.match_suggest_none") }),
    decideRow(entry));
}

function matchItem(entry) {
  const photoBtn = entry.place_id ? el("button", {
    type: "button", class: "small match-item-action",
    text: t("page.photos"), onclick: () => openPhotoModal(entry.place_id)
  }) : null;
  return el("li", { class: "match-item" },
    el("span", { text: entry.text }),
    photoBtn);
}

function matchGroup(key, entries) {
  if (!entries.length) return null;
  const isUnclear = key === "unclear";
  return el("section", { class: `match-group match-${key}` },
    el("h4", {}, t(`page.mgroup.${key}`), el("span", { class: "count", text: ` (${entries.length})` })),
    el("p", { class: "hint", text: t(`page.mgroup_help.${key}`) }),
    el("ul", { class: isUnclear ? "match-cards" : "match-lines" },
      ...entries.map((e) => (isUnclear ? unclearCard(e) : matchItem(e)))));
}

async function choosePlaceId(entry, placeId) {
  if (state.busy) return;
  const report = $("report");
  setBusy(true);
  report.replaceChildren(el("p", { class: "hint", text: t("page.match_saving") }));
  let version;
  try {
    version = (await api(`/api/clips/${entry.clip_id}`)).version;
    await api(`/api/clips/${entry.clip_id}/places/${entry.number}/place-id`, { version, place_id: placeId });
  } catch (e) {
    setBusy(false);
    report.replaceChildren(el("p", { class: "error", role: "alert", text: t("page.match_choice_failed", { reason: e.message }) }),
      el("div", { class: "row match-foot" }, matchAgainButton()));
    return;
  }
  setBusy(false);
  await runMatch(false);
}

function renderMatch(result) {
  const g = result.groups;
  const counts = Object.fromEntries(MGROUPS.map((k) => [k, g[k].length]));
  const total = MGROUPS.reduce((n, k) => n + counts[k], 0);
  const applied = result.applied;
  const canSave = !applied && (counts.matched > 0 || counts.new > 0);
  const maps = Array.isArray(result.maps_problems) ? result.maps_problems : [];
  const foot = el("div", { class: "row match-foot" },
    canSave ? el("button", { type: "button", class: "primary", disabled: state.busy, text: t("page.match_apply"), onclick: () => runMatch(true) }) : null,
    matchAgainButton(), applied ? nextStepLink("match") : null);
  $("report").replaceChildren(
    el("div", { class: "match-report" },
      el("h2", { text: applied ? t("page.match_applied_head") : t("page.match_preview_head") }),
      applied ? el("p", { class: "ok", text: t("page.match_applied_msg") }) : null,
      el("p", { class: "match-summary", text: t("page.match_summary", counts) }),
      ...(result.place_notes || []).map((note) => el("p", { class: "notice", text: note })),
      total === 0 ? el("p", { class: "empty", text: t("page.match_nothing") }) : null,
      ...MGROUPS.map((k) => matchGroup(k, g[k])).filter(Boolean),
      maps.length ? el("section", { class: "match-group" },
        el("h4", { text: t("page.match_maps_problems") }),
        el("ul", { class: "problems" }, ...maps.map((m) => el("li", { text: m })))) : null,
      el("p", { class: "hint", text: t("page.match_skipped", { count: result.skipped }) }),
      canSave ? el("p", { class: "hint", text: t("page.match_apply_hint") }) : null,
      foot));
  $("report").focus();
}

async function start() {
  try {
    await loadTexts();
  } catch (e) {
    showAlert(e.message);
    return;
  }
  renderSteps("match");
  initPhotoWindow();
  fillRangeInputs();
  const readRange = () => { state.range = readRangeInputs(); };
  $("range-from").addEventListener("input", readRange);
  $("range-to").addEventListener("input", readRange);
  $("preview").addEventListener("click", () => runMatch(false));
  readRange();
  document.querySelector("main").removeAttribute("aria-busy");
}

start();
