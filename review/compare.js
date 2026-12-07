"use strict";

// The Compare box (Match step): a published place's team fields, editable, beside what this clip says. The team clicks
// a green line to copy it, edits the boxes, then saves the row (Publish keeps those fields). Optional.
// The helpers up to "the page" are pure (tested in node); the rest draws the box.

const COMPARE_SCALARS = ["place_name", "area", "google_maps_url"];
const COMPARE_LISTS = ["category", "price_range", "area_description", "opening_hours", "menu_items"];
// The maps link is part of the row (and is sent back unchanged) but is not shown in the box.
const COMPARE_SHOWN = ["place_name", "area", ...COMPARE_LISTS];
const compares = {};   // place_id -> one box's state, for the clip now open

// Same compare form as norm() in tvna_common.py: capitals and spaces ignored.
function compareKey(value) {
  return typeof value === "string" ? value.normalize("NFC").split(/\s+/).join("").toLowerCase() : "";
}

function compareCopy(fields) {
  const out = {};
  for (const f of COMPARE_SCALARS) out[f] = typeof fields[f] === "string" ? fields[f] : null;
  for (const f of COMPARE_LISTS) out[f] = Array.isArray(fields[f]) ? fields[f].filter((x) => typeof x === "string") : [];
  return out;
}

function compareHas(list, item) {
  const key = compareKey(item);
  return list.some((x) => compareKey(x) === key);
}

function compareNewItems(work, clip, field) {
  return clip[field].filter((item) => !compareHas(work[field], item));
}

// The clip's text for a one-value field when it says something the place does not.
function compareNewValue(work, clip, field) {
  const value = textOrNull(clip[field]);
  return value && compareKey(value) !== compareKey(work[field]) ? value : null;
}

function compareAdd(work, field, item) {
  const text = textOrNull(item);
  if (text && !compareHas(work[field], text)) work[field].push(text);
}

// One item per line in the edit box: blank lines dropped, repeats (capitals/spaces ignored) removed.
function compareLines(text) {
  const out = [];
  for (const line of String(text).split("\n")) compareAdd({ x: out }, "x", line);
  return out;
}

function compareText(list) { return list.join("\n"); }

// What the save route gets: "" -> null for the three texts, lists as they are.
function compareBody(work) {
  const out = {};
  for (const f of COMPARE_SCALARS) out[f] = textOrNull(work[f]);
  for (const f of COMPARE_LISTS) out[f] = [...work[f]];
  return out;
}

function compareDirty(st) {
  return JSON.stringify(compareBody(st.work)) !== JSON.stringify(compareBody(st.saved));
}

// Edits not saved yet: Publish would not use them, so doPublish asks first.
function compareUnsaved() {
  return Object.values(compares).some(compareDirty);
}

function compareStats(published) {
  return { popularity: published.popularity, mentions: published.mentions.length, photos: published.photos.length };
}

function compareApply(st, published) {
  st.publishedAt = published.published_at;
  st.saved = compareCopy(published);
  st.work = compareCopy(published);
  st.stats = compareStats(published);
}

// The photo urls of a place (anything that is not an entry with a text url is left out).
function compareUrls(photos) {
  return (Array.isArray(photos) ? photos : []).filter((x) => x && typeof x.url === "string" && x.url).map((x) => x.url);
}

function compareStart(placeId, number, answer) {
  const st = { placeId, number, clip: compareCopy(answer.clip), message: null, stale: false, photos: null, photoMax: 5 };
  compareApply(st, answer.published);
  return st;
}

// --- the page ---

function compareRefreshButtons(st) {
  const dirty = compareDirty(st);
  if ($(`cmp-save-${st.placeId}`)) $(`cmp-save-${st.placeId}`).disabled = !dirty || state.busy;
}

function compareScalarNow(st, field) {
  const id = `cmp-${st.placeId}-${field}`;
  if (field === "area") {
    const options = [["", t("page.area_none")], ...state.choices.areas.map((a) => [a.district, `${a.district} (${a.district_km})`])];
    if (st.work.area && !options.some(([v]) => v === st.work.area)) options.push([st.work.area, t("page.area_bad", { value: st.work.area })]);
    const select = selectOf(id, options, st.work.area || "");
    select.addEventListener("change", () => { st.work.area = textOrNull(select.value); compareRefreshButtons(st); });
    return select;
  }
  return el("input", { type: "text", id, value: st.work[field] || "",
    oninput: (e) => { st.work[field] = e.target.value; compareRefreshButtons(st); } });
}

// The clip column is read-only boxes (same look as the edit boxes): a value this place does not have yet is green.
function compareLine(text, isNew) {
  return el("input", { type: "text", readonly: true, class: `cmp-line${isNew ? " cmp-new" : ""}`, value: text, "aria-label": text });
}

function compareScalarClip(st, field) {
  const value = textOrNull(st.clip[field]);
  if (!value) return el("input", { type: "text", readonly: true, class: "cmp-line cmp-none", placeholder: t("page.compare_none") });
  return compareLine(value, Boolean(compareNewValue(st.work, st.clip, field)));
}

// The same tick-box drop-down as the Clean step (categories come from state.choices).
function compareCategoryNow(st) {
  const picker = categoryPicker(st.work.category);
  picker.id = `cmp-${st.placeId}-category`;
  picker.addEventListener("change", () => {
    st.work.category = [...picker.querySelectorAll("input:checked")].map((input) => input.value);
    compareRefreshButtons(st);
  });
  return picker;
}

function compareListNow(st, field) {
  if (field === "category") return compareCategoryNow(st);
  const box = el("textarea", { id: `cmp-${st.placeId}-${field}`, rows: Math.max(1, st.work[field].length), text: compareText(st.work[field]),
    "aria-label": t(`page.compare_f.${field}`) });
  box.addEventListener("input", () => {
    st.work[field] = compareLines(box.value);
    box.rows = Math.max(1, box.value.split("\n").length);
    compareRefreshButtons(st);
  });
  return box;
}

// Same box as the edit box (one item per line), read-only; green when the clip has an item the place does not.
function compareListClip(st, field) {
  const items = st.clip[field];
  const isNew = compareNewItems(st.work, st.clip, field).length > 0;
  return el("textarea", { readonly: true, rows: Math.max(1, items.length), class: `cmp-line${isNew ? " cmp-new" : ""}`,
    text: compareText(items), placeholder: t("page.compare_none"), "aria-label": t(`page.compare_f.${field}`) });
}

function compareRow(st, field) {
  const scalar = COMPARE_SCALARS.includes(field);
  return el("div", { class: "cmp-row" },
    el("h5", { class: "cmp-label", text: t(`page.compare_f.${field}`) }),
    el("div", { class: "cmp-col" }, scalar ? compareScalarNow(st, field) : compareListNow(st, field)),
    el("div", { class: "cmp-col" }, scalar ? compareScalarClip(st, field) : compareListClip(st, field)));
}

// Click a small photo to see it bigger; click anywhere or press Esc to close.
function compareEnlarge(url, alt) {
  const close = () => { overlay.remove(); window.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  const overlay = el("div", { class: "modal-backdrop cmp-big", role: "dialog", "aria-modal": "true", onclick: close },
    el("img", { class: "cmp-big-img", src: url, alt }));
  window.addEventListener("keydown", onKey);
  document.body.append(overlay);
}

// The place's photos now (tvna.photos). A new one reaches the row at the next Publish.
function comparePhotos(st) {
  const urls = st.photos || [];
  const full = urls.length >= st.photoMax;
  const name = st.saved.place_name || t("page.no_name");
  return el("div", { class: "cmp-photos" },
    el("h5", { class: "cmp-label", text: t("page.compare_photos", { count: urls.length, max: st.photoMax }) }),
    el("div", { class: "cmp-strip" },
      ...(st.photos === null ? [el("span", { class: "hint", text: t("page.loading") })]
        : urls.length ? urls.map((url, i) => el("button", { type: "button", class: "cmp-thumb",
          "aria-label": t("page.compare_photo_open", { number: i + 1 }), onclick: () => compareEnlarge(url, name) },
          el("img", { src: url, alt: "", loading: "lazy" })))
        : [el("span", { class: "hint", text: t("page.compare_photo_none") })]),
      el("button", { type: "button", class: "small", text: t("page.compare_photo_add"),
        disabled: st.photos === null || full, title: full ? t("page.compare_photo_full", { max: st.photoMax }) : null,
        onclick: () => openPhotoModal(st.placeId) })));
}

async function compareLoadPhotos(st) {
  try {
    const answer = await api(`/api/places/${st.placeId}/photos`);
    st.photos = compareUrls(answer.photos);
    if (typeof answer.max === "number") st.photoMax = answer.max;
  } catch (e) {
    st.photos = [];
    st.message = { text: t("page.photo_load_failed", { reason: e.message }), kind: "error" };
  }
  compareRender(st);
}

function compareRender(st) {
  const box = $(`cmp-${st.placeId}`);
  if (!box) return;
  const name = st.saved.place_name || t("page.no_name");
  box.replaceChildren(
    el("div", { class: "cmp-top" },
      el("h4", { text: t("page.compare_heading", { name }) }),
      el("button", { type: "button", class: "small primary", id: `cmp-save-${st.placeId}`, text: t("page.compare_save"),
        disabled: !compareDirty(st) || state.busy, onclick: () => compareSave(st) })),
    el("p", { class: "hint cmp-hint", text: t("page.compare_hint", st.stats) }),
    el("div", { class: "cmp-head" }, el("span"), el("span", { text: t("page.compare_now") }), el("span", { text: t("page.compare_clip") })),
    ...COMPARE_SHOWN.map((f) => compareRow(st, f)),
    comparePhotos(st),
    el("div", { class: `message ${st.message ? st.message.kind : ""}`, role: "status" },
      st.message ? el("span", { text: st.message.text }) : null,
      st.stale ? el("button", { type: "button", class: "small", text: t("page.compare_reload"),
        onclick: () => compareReload(st) }) : null));
}

async function compareSave(st) {
  if (state.busy) return;
  state.busy = true;
  st.message = { text: t("page.compare_saving"), kind: "" };
  st.stale = false;
  compareRender(st);
  try {
    const answer = await api(`/api/places/${st.placeId}/compare`, { published_at: st.publishedAt, fields: compareBody(st.work) });
    compareApply(st, answer.published);
    st.message = { text: t("page.compare_saved"), kind: "ok" };
  } catch (e) {
    st.stale = e.status === 409;
    st.message = { text: t("page.compare_failed", { reason: e.message }), kind: "error" };
  }
  state.busy = false;
  compareRender(st);
}

async function compareFetch(placeId, number) {
  return api(`/api/places/${placeId}/compare?clip=${encodeURIComponent(state.openClip)}&n=${number}`);
}

// After a 409: take the row as it is now (the person's unsaved edits are dropped) and keep going.
async function compareReload(st) {
  try {
    const answer = await compareFetch(st.placeId, st.number);
    compareApply(st, answer.published);
    st.clip = compareCopy(answer.clip);
    st.message = null;
    st.stale = false;
  } catch (e) {
    st.message = { text: t("page.compare_failed", { reason: e.message }), kind: "error" };
  }
  compareRender(st);
}

// One box per place that already has a published row. A place with no row yet (404) gets none.
// Returns how many boxes were drawn and whether a load failed; null when another clip was opened meanwhile.
async function loadCompares(places) {
  const host = $("compare-host");
  if (!host) return null;
  for (const key of Object.keys(compares)) delete compares[key];
  const result = { boxes: 0, failed: false };
  for (const p of places) {
    if (!realId(p.place_id)) continue;
    try {
      const answer = await compareFetch(p.place_id, p.number);
      if ($("compare-host") !== host) return null;
      compares[p.place_id] = compareStart(p.place_id, p.number, answer);
      host.append(el("section", { class: "compare", id: `cmp-${p.place_id}` }));
      compareRender(compares[p.place_id]);
      compareLoadPhotos(compares[p.place_id]);
      result.boxes += 1;
    } catch (e) {
      if ($("compare-host") !== host) return null;
      if (e.status !== 404) {
        result.failed = true;
        host.append(el("p", { class: "error", text: t("page.compare_load_failed", { reason: e.message }) }));
      }
    }
  }
  return result;
}

// --- right after "same place" in the Match step ---

// state.compareAfter = { clipId, placeId, number } is set when the team picks an existing place.
function compareAfterBody() {
  const { placeId, number } = state.compareAfter;
  queueMicrotask(async () => {
    const result = await loadCompares([{ place_id: placeId, number }]);
    if (result && !result.boxes && !result.failed) compareContinue();   // no published row: nothing to compare
  });
  return el("div", {},
    el("p", { class: "notice", text: t("page.compare_after_intro") }),
    el("div", { id: "compare-host" }, el("p", { class: "hint", text: t("page.loading") })),
    el("div", { class: "row" }, el("button", { type: "button", class: "primary", id: "b-compare-continue",
      text: t("page.compare_continue"), onclick: compareContinue })),
    el("div", { id: "compare-message", class: "message", role: "status" }));
}

function compareContinue() {
  if (compareUnsaved()) {
    const box = $("compare-message");
    if (box) { box.className = "message error"; box.replaceChildren(el("span", { text: t("page.compare_unsaved") })); }
    return;
  }
  state.compareAfter = null;
  renderDetail(true);
}
