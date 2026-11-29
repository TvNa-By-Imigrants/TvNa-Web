"use strict";

// --- Step 2, Match (stage 5c): a to-do list of verified places that still have no place_id ---
// Open one place at a time, look for the same place in the place files, then give it an existing id or "new".

const state = { clips: [], range: { from: null, to: null }, open: null, place: null, version: null, busy: false, flash: null };

function clipNumber(clipId) {
  return Number(clipId.slice(3));
}

function inRange(clipId) {
  const n = clipNumber(clipId);
  const { from, to } = state.range;
  return (from === null || n >= from) && (to === null || n <= to);
}

// To match = verified in 5b but still without a place_id (an existing id or "new" means done, so it leaves the list).
function toMatch(place) {
  const id = place.place_id;
  return place.verification_status === "verified" && !(typeof id === "string" && id.trim());
}

function todoPlaces() {
  const shown = [];
  for (const clip of state.clips.filter((c) => inRange(c.clip_id))) {
    for (const place of clip.places || []) {
      if (toMatch(place)) shown.push({ clipId: clip.clip_id, number: place.number });
    }
  }
  return shown;
}

// --- the to-do list ---

function placeButton(clip, place) {
  const isOpen = state.open && state.open.clipId === clip.clip_id && state.open.number === place.number;
  return el("li", {},
    el("a", { class: "place-link", href: `#${clip.clip_id}/${place.number}`, "aria-current": isOpen ? "true" : null },
      el("span", { class: "place-name", text: `${place.number}. ${place.place_name || t("page.no_name")}` })));
}

function clipBlock(clip) {
  const places = (clip.places || []).filter(toMatch);
  if (!places.length) return null;
  return el("li", { class: "clip" },
    el("p", { class: "clip-head" }, el("strong", { text: clip.clip_id }), clip.caption ? ` ${clip.caption}` : null),
    el("ul", { class: "places" }, ...places.map((p) => placeButton(clip, p))));
}

function renderList() {
  const blocks = state.clips.filter((c) => inRange(c.clip_id)).map(clipBlock).filter(Boolean);
  if (blocks.length) {
    $("clips").replaceChildren(el("ul", { class: "clip-list" }, ...blocks));
    return;
  }
  // Nothing left to match: the step is done, so offer the next step (its button is null until Publish is built).
  const empty = !state.clips.length ? t("page.no_clips") : t("page.match_all_done");
  const next = state.clips.length ? nextStepLink("match") : null;
  $("clips").replaceChildren(el("p", { class: "empty", text: empty }), ...(next ? [next] : []));
}

async function loadList() {
  state.clips = (await api("/api/clips")).clips;
  renderList();
}

function readRange() {
  state.range = readRangeInputs();
  renderList();
}

// --- one place: pick the same place, or new ---

function suggestionCard(found) {
  const photos = found.photos === null ? t("page.same_photos_bad") : t("page.same_photos", { count: found.photos });
  const link = typeof found.google_maps_url === "string" && found.google_maps_url.startsWith("https://") ? found.google_maps_url : null;
  const others = (Array.isArray(found.aliases) ? found.aliases : []).filter((name) => name !== found.place_name);
  return el("li", { class: "same" },
    el("p", {}, el("strong", { text: found.place_name || t("page.no_name") }), ` ${found.place_id}`),
    others.length ? el("p", { class: "hint", text: t("page.same_also", { names: others.join(", ") }) }) : null,
    el("p", {}, el("span", { class: found.why === "link" ? "badge badge-ready" : "badge",
      text: found.why === "link" ? t("page.same_link") : t("page.same_name", { score: found.score }) }),
      ` ${found.area || ""} · ${photos}`),
    link ? el("p", {}, el("a", { href: link, target: "_blank", rel: "noopener noreferrer", text: t("page.same_open") })) : null,
    el("button", { type: "button", class: "small primary", disabled: state.busy,
      text: t("page.match_use_id", { place_id: found.place_id }), onclick: () => choose(found.place_id) }));
}

async function searchSame() {
  const box = $("same-results");
  if (!box) return;
  const place = state.place;
  const names = [place.place_name, ...(Array.isArray(place.place_name_alt) ? place.place_name_alt : [])]
    .filter((n) => typeof n === "string" && n.trim());
  const query = new URLSearchParams();
  for (const name of names) query.append("q", name);
  if (typeof place.google_maps_url === "string" && place.google_maps_url.trim()) query.append("maps", place.google_maps_url);
  box.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
  try {
    const found = (await api(`/api/places?${query}`)).places;
    box.replaceChildren(found.length
      ? el("ul", { class: "same-list" }, ...found.map(suggestionCard))
      : el("p", { class: "empty", text: t("page.match_same_none") }));
  } catch (e) {
    box.replaceChildren(el("p", { class: "error", text: t("page.same_failed", { reason: e.message }) }));
  }
}

function decideRow() {
  return el("div", { class: "decide row" },
    el("button", { type: "button", class: "small", disabled: state.busy, text: t("page.match_search_again"), onclick: searchSame }),
    el("button", { type: "button", class: "small", disabled: state.busy, text: t("page.match_is_new"), onclick: () => choose("new") }));
}

function showMessage(text, kind = "", withReload = false) {
  const box = $("match-message");
  if (!box) return;
  box.className = `message ${kind}`;
  const reload = el("button", { type: "button", class: "small", text: t("page.reload"), onclick: () => openPlace(state.open, true) });
  box.replaceChildren(el("span", { text }), ...(withReload ? [reload] : []));
}

function renderDetail(data, place, open) {
  const maps = typeof place.google_maps_url === "string" && place.google_maps_url.startsWith("https://") ? place.google_maps_url : null;
  const alts = (Array.isArray(place.place_name_alt) ? place.place_name_alt : []).filter((n) => typeof n === "string" && n.trim());
  $("detail").replaceChildren(...[
    el("div", { class: "detail-head" },
      el("h2", { text: t("page.place_of", { clip_id: open.clipId, number: open.number, count: data.places.length }) }),
      el("p", {}, el("strong", { text: place.place_name || t("page.no_name") }), place.area ? ` · ${place.area}` : null)),
    alts.length ? el("p", { class: "hint", text: t("page.same_also", { names: alts.join(", ") }) }) : null,
    maps ? el("p", {}, el("a", { href: maps, target: "_blank", rel: "noopener noreferrer", text: t("page.same_open") })) : null,
    el("p", { class: "hint", text: t("page.match_intro") }),
    el("section", { class: "same-box" },
      el("h3", { text: t("page.match_same_heading") }),
      el("div", { id: "same-results" })),
    decideRow(),
    el("div", { id: "match-message", class: "message", role: "status" }),
  ].filter(Boolean));
  searchSame();
  if (state.flash) {
    showMessage(state.flash.text, state.flash.kind);
    state.flash = null;
  }
}

function nextAfter(open) {
  const shown = todoPlaces();
  const at = shown.findIndex((p) => p.clipId === open.clipId && p.number === open.number);
  return at >= 0 ? shown[at + 1] || null : shown[0] || null;
}

async function choose(placeId) {
  if (state.busy || !state.open) return;
  const open = state.open;
  const next = nextAfter(open);
  state.busy = true;
  showMessage(t("page.match_saving"));
  try {
    const answer = await api(`/api/clips/${open.clipId}/places/${open.number}/place-id`, { version: state.version, place_id: placeId });
    const saved = t("page.match_saved", { clip_id: open.clipId, number: open.number, place_id: answer.place_id });
    await loadList();
    if (next) {
      // The saved place has left the list; move to the next one and show the confirmation there.
      state.flash = { text: saved, kind: "ok" };
      location.hash = `#${next.clipId}/${next.number}`;
    } else {
      // Nothing left to match: clear the hash (no reload) and confirm here; the list shows "all matched".
      history.replaceState(null, "", location.pathname + location.search);
      state.open = null;
      state.place = null;
      state.version = null;
      $("detail").replaceChildren(el("p", { class: "message ok", role: "status", text: saved }));
    }
  } catch (e) {
    state.busy = false;
    showMessage(t("page.match_choice_failed", { reason: e.message }), "error", e.status === 409);
    return;
  }
  state.busy = false;
}

// --- opening a place ---

function parseHash() {
  const m = /^#(PP-[0-9]+)\/([0-9]{1,4})$/.exec(location.hash);
  return m ? { clipId: m[1], number: Number(m[2]) } : null;
}

async function openPlace(open, again = false) {
  const detail = $("detail");
  if (!open) {
    state.open = null;
    state.place = null;
    state.version = null;
    const done = state.clips.length && todoPlaces().length === 0;
    const kids = [el("p", { class: "empty", text: done ? t("page.match_all_done") : t("page.match_pick") })];
    if (state.flash) {
      kids.unshift(el("p", { class: `message ${state.flash.kind}`, role: "status", text: state.flash.text }));
      state.flash = null;
    }
    detail.replaceChildren(...kids);
    renderList();
    return;
  }
  if (!again && state.open && state.open.clipId === open.clipId && state.open.number === open.number) return;
  state.open = open;
  renderList();
  detail.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
  try {
    const data = await api(`/api/clips/${open.clipId}`);
    const place = data.clip.fields[open.number - 1];
    if (!place || typeof place !== "object") {
      throw new ApiError(404, t("review.no_place", { number: open.number, count: data.clip.fields.length }));
    }
    state.place = place;
    state.version = data.version;
    renderDetail(data, place, open);
    if (!again) detail.focus();
  } catch (e) {
    detail.replaceChildren(el("p", { class: "error", role: "alert", text: e.message }));
  }
}

// --- start ---

async function start() {
  try {
    await loadTexts();
  } catch (e) {
    showAlert(e.message);
    return;
  }
  renderSteps("match");
  try {
    fillRangeInputs();
    $("range-from").addEventListener("input", readRange);
    $("range-to").addEventListener("input", readRange);
    state.range = readRangeInputs();
    $("clips").replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
    await loadList();
    window.addEventListener("hashchange", () => openPlace(parseHash()));
    await openPlace(parseHash());
  } catch (e) {
    showAlert(e.message);
  } finally {
    document.querySelector("main").removeAttribute("aria-busy");
  }
}

start();
