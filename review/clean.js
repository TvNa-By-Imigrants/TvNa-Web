"use strict";

const GROUPS = ["all", "problems", "to_review", "ready", "rejected"];
const FORM_FIELDS = ["place_name", "place_name_alt", "area", "google_maps_url", "cleaner_note"];
const MAPS_SEARCH = "https://www.google.com/maps/search/?api=1&query=";

const state = {
  choices: null, clips: [], filter: "all", range: { from: null, to: null },
  open: null, form: null, initial: null, busy: false, flash: null,
};

function lines(value) {
  return value.split("\n").map((line) => line.trim()).filter(Boolean);
}

function clipNumber(clipId) {
  return Number(clipId.slice(3));
}

// --- the clip list ---

function inRange(clipId) {
  const n = clipNumber(clipId);
  const { from, to } = state.range;
  return (from === null || n >= from) && (to === null || n <= to);
}

function visiblePlaces() {
  const shown = [];
  for (const clip of state.clips.filter((c) => inRange(c.clip_id))) {
    for (const place of clip.places || []) {
      if (state.filter === "all" || place.group === state.filter) shown.push({ clipId: clip.clip_id, number: place.number });
    }
  }
  return shown;
}

function groupCounts() {
  const counts = Object.fromEntries(GROUPS.map((g) => [g, 0]));
  for (const clip of state.clips.filter((c) => inRange(c.clip_id))) {
    if (clip.error) counts.problems += 1;
    for (const place of clip.places || []) {
      counts.all += 1;
      counts[place.group] += 1;
    }
  }
  return counts;
}

function problemLine(clip, place) {
  return el("li", {}, el("a", { href: `#${clip.clip_id}/${place.number}`,
    text: `${clip.clip_id} ${place.number}. ${place.place_name || t("page.no_name")}` }),
    ` ${t("page.problem_count", { count: place.problems })}`);
}

async function checkClips() {
  const box = $("check-result");
  box.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
  try {
    await loadList();
  } catch (e) {
    box.replaceChildren(el("p", { class: "error", text: e.message }));
    return;
  }
  const mine = state.clips.filter((c) => inRange(c.clip_id));
  const counts = groupCounts();
  const notYet = mine.filter((c) => c.places === null && !c.error).length;
  const lines = mine.flatMap((clip) => (clip.error ? [el("li", { text: clip.error })]
    : Array.isArray(clip.places) && !clip.places.length
      ? [el("li", { text: `${clip.clip_id}: ${t("page.no_places")}` })]
      : (clip.places || []).filter((p) => p.group === "problems").map((p) => problemLine(clip, p))));
  box.replaceChildren(
    el("p", { text: t("page.check_summary", { ...counts, not_yet: notYet }) }),
    lines.length ? el("p", { class: "error", text: t("page.check_fix") }) : el("p", { class: "ok", text: t("page.check_ok") }),
    ...(lines.length ? [el("ul", { class: "problems" }, ...lines)] : [nextStepLink("clean")]));
}

function renderFilters() {
  const counts = groupCounts();
  $("filters").replaceChildren(...GROUPS.map((group) => el("button", {
    type: "button", class: "chip", "aria-pressed": String(state.filter === group),
    text: t("page.filter_count", { label: t(`page.group.${group}`), count: counts[group] }),
    onclick: () => { state.filter = group; remember(STORE.filter, group); renderList(); },
  })));
}

function placeButton(clip, place) {
  const isOpen = state.open && state.open.clipId === clip.clip_id && state.open.number === place.number;
  return el("li", {},
    el("a", { class: "place-link", href: `#${clip.clip_id}/${place.number}`, "aria-current": isOpen ? "true" : null },
      el("span", { class: "place-name", text: `${place.number}. ${place.place_name || t("page.no_name")}` }),
      el("span", { class: `badge badge-${place.group}`, text: t(`page.group.${place.group}`) }),
      place.problems ? el("span", { class: "count", text: t("page.problem_count", { count: place.problems }) }) : null));
}

function clipBlock(clip) {
  const places = (clip.places || []).filter((p) => state.filter === "all" || p.group === state.filter);
  const showError = clip.error && (state.filter === "all" || state.filter === "problems");
  const notYet = clip.places === null && !clip.error && state.filter === "all";
  const noPlaces = Array.isArray(clip.places) && !clip.places.length && !clip.error && state.filter === "all";
  if (!places.length && !showError && !notYet && !noPlaces) return null;
  return el("li", { class: "clip" },
    el("p", { class: "clip-head" }, el("strong", { text: clip.clip_id }), clip.caption ? ` ${clip.caption}` : null),
    showError ? el("p", { class: "error", text: clip.error }) : null,
    notYet ? el("p", { class: "hint" }, t("page.not_stage4"), " ",
      el("button", { type: "button", class: "small", text: t("page.prepare"),
        onclick: () => prepareClip(clip.clip_id) })) : null,
    noPlaces ? el("p", { class: "hint", text: t("page.no_places") }) : null,
    places.length ? el("ul", { class: "places" }, ...places.map((p) => placeButton(clip, p))) : null);
}

function renderList() {
  renderFilters();
  const blocks = state.clips.filter((c) => inRange(c.clip_id)).map(clipBlock).filter(Boolean);
  const empty = state.clips.length ? t("page.list_empty") : t("page.no_clips");
  $("clips").replaceChildren(blocks.length ? el("ul", { class: "clip-list" }, ...blocks) : el("p", { class: "empty", text: empty }));
}

async function loadList() {
  state.clips = (await api("/api/clips")).clips;
  renderList();
}

// --- a clip with no places yet: run stages 2-4, then show it ---

async function prepareClip(clipId) {
  if (state.busy) return;
  state.busy = true;
  const detail = $("detail");
  detail.replaceChildren(el("p", { class: "hint", text: t("page.preparing", { clip_id: clipId }) }));
  try {
    await api("/api/prepare", { clip_id: clipId });
    await pollPrepare(clipId);
  } catch (e) {
    state.busy = false;
    detail.replaceChildren(el("p", { class: "error", role: "alert", text: e.message }));
  }
}

async function pollPrepare(clipId) {
  const detail = $("detail");
  let s;
  try {
    s = await api("/api/prepare");
  } catch (e) {
    state.busy = false;
    detail.replaceChildren(el("p", { class: "error", text: e.message }));
    return;
  }
  if (s.running) {
    detail.replaceChildren(
      el("p", { class: "hint", text: t("page.preparing", { clip_id: clipId }) }),
      el("p", { class: "hint", text: `${s.stage || ""} (${s.current}/${s.total})` }),
      ...(s.output || []).map((line) => el("pre", { class: "hint", text: line })));
    setTimeout(() => pollPrepare(clipId), 1500);
    return;
  }
  state.busy = false;
  if (s.error) {
    detail.replaceChildren(el("p", { class: "error", role: "alert",
      text: t("page.prepare_failed", { reason: s.error }) }),
      ...(s.output || []).map((line) => el("pre", { class: "hint", text: line })));
    return;
  }
  await loadList();
  const clip = state.clips.find((c) => c.clip_id === clipId);
  const first = clip && (clip.places || [])[0];
  if (first) await openPlace({ clipId: clipId, number: first.number }, true);
  else detail.replaceChildren(el("p", { class: "ok",
    text: t("page.prepare_done_no_places", { clip_id: clipId }) }));
}

function readRange() {
  state.range = readRangeInputs();
  renderList();
}

// --- one place: what the video says ---

function section(title, ...kids) {
  return el("section", { class: "block" }, el("h3", { text: title }), ...kids);
}

function transcript(segments, used) {
  if (!segments.length) return el("p", { class: "empty", text: t("page.no_transcript") });
  const ids = new Set(Array.isArray(used) ? used : []);
  return el("ol", { class: "transcript", start: "0" }, ...segments.map((s) => el("li",
    { value: String(s.id), class: ids.has(s.id) ? "used" : null }, ids.has(s.id) ? el("mark", { text: s.text }) : s.text)));
}

function flagList(flags) {
  const known = flags.filter((f) => typeof f === "string");
  if (!known.length) return el("p", { class: "empty", text: t("page.no_flags") });
  return el("dl", { class: "flags" }, ...known.map((flag) => el("div", { class: "notice" },
    el("dt", {}, el("code", { text: flag })),
    el("dd", { text: `flag.${flag}` in TEXTS ? t(`flag.${flag}`) : t("flag.unknown") }))));
}

function problemList(problems) {
  if (!problems.length) return el("p", { class: "ok", text: t("page.no_problems") });
  return el("div", {}, el("ul", { class: "problems" }, ...problems.map((p) => el("li", { text: p }))),
    el("p", { class: "hint", text: t("page.problems_elsewhere") }));
}

function sourceSide(data, place, info) {
  const source = data.clip.source && typeof data.clip.source === "object" ? data.clip.source : {};
  const video = typeof source.url === "string" && source.url.startsWith("https://") ? source.url : null;
  return el("div", { class: "source" },
    video ? el("p", {}, el("a", { href: video, target: "_blank", rel: "noopener noreferrer", text: t("page.open_video") })) : null,
    section(t("page.problems"), problemList(info.problems)),
    info.next_step ? section(t("page.next_step"), el("p", { class: "notice", text: info.next_step })) : null,
    section(t("page.flags"), flagList(Array.isArray(place.flags) ? place.flags : [])),
    section(t("page.caption"), el("p", { class: "caption", text: textOrNull(source.caption) || t("page.no_caption") })),
    textOrNull(place.area_description) ? section(t("page.area_description"), el("p", { text: place.area_description })) : null,
    textOrNull(place.evidence_text) ? section(t("page.evidence"), el("blockquote", { text: place.evidence_text })) : null,
    section(t("page.transcript"), el("p", { class: "hint", text: t("page.transcript_hint") }),
      transcript(data.segments || [], place.segment_ids)));
}

// --- one place: the form ---

function field(id, labelKey, control, { required = false, placeholderKey = null, aside = null } = {}) {
  if (placeholderKey) control.placeholder = t(placeholderKey);
  return el("div", { class: "field" },
    el("div", { class: "label-row" },
      el("label", { for: id }, t(labelKey), required ? el("span", { class: "req", "aria-hidden": "true", text: " *" }) : null),
      aside),
    control);
}

function selectOf(id, options, value) {
  return el("select", { id }, ...options.map(([v, label]) => el("option", { value: v, selected: v === value, text: label })));
}

function areaSelect(value) {
  const options = [["", t("page.area_none")], ...state.choices.areas.map((a) => [a.district, `${a.district} (${a.district_km})`])];
  if (typeof value === "string" && value && !options.some(([v]) => v === value)) options.push([value, t("page.area_bad", { value })]);
  return selectOf("f-area", options, typeof value === "string" ? value : "");
}

function reviewerSelect(cleanedBy) {
  const names = [...state.choices.reviewers];
  if (typeof cleanedBy === "string" && cleanedBy && !names.includes(cleanedBy)) names.push(cleanedBy);
  const value = typeof cleanedBy === "string" && cleanedBy ? cleanedBy : recall(STORE.name, "");
  return selectOf("f-reviewer", [["", t("page.reviewer_pick")], ...names.map((n) => [n, n])], names.includes(value) ? value : "");
}

function formValues() {
  return {
    place_name: textOrNull($("f-name").value),
    place_name_alt: lines($("f-alt").value),
    area: textOrNull($("f-area").value),
    google_maps_url: textOrNull($("f-maps").value),
    cleaner_note: textOrNull($("f-note").value),
  };
}

function changedFields() {
  const now = formValues();
  return Object.fromEntries(FORM_FIELDS.filter((k) => JSON.stringify(now[k]) !== JSON.stringify(state.initial[k])).map((k) => [k, now[k]]));
}

function swapName(other) {
  const current = textOrNull($("f-name").value);
  const alt = lines($("f-alt").value).map((name) => (name === other ? current : name)).filter(Boolean);
  $("f-name").value = other;
  $("f-alt").value = alt.join("\n");
  formChanged();
}

function renderSwaps() {
  const current = textOrNull($("f-name").value);
  $("f-swaps").replaceChildren(...lines($("f-alt").value).filter((n) => n !== current).map((name) =>
    el("button", { type: "button", class: "small", text: t("page.use_name", { name }), onclick: () => swapName(name) })));
}

function readyToVerify() {
  const v = formValues();
  const district = state.choices.areas.some((a) => a.district === v.area);
  return Boolean(v.place_name && district && v.google_maps_url && $("f-reviewer").value);
}

function formChanged() {
  renderSwaps();
  const name = textOrNull($("f-name").value);
  const maps = $("f-maps-search");
  maps.href = name ? MAPS_SEARCH + encodeURIComponent(name) : "#";
  maps.setAttribute("aria-disabled", String(!name));
  $("b-verify").disabled = state.busy || !readyToVerify();
  $("verify-hint").hidden = readyToVerify();
}

function sameCard(found) {
  const photos = found.photos === null ? t("page.same_photos_bad") : t("page.same_photos", { count: found.photos });
  const link = typeof found.google_maps_url === "string" && found.google_maps_url.startsWith("https://") ? found.google_maps_url : null;
  const others = found.aliases.filter((name) => name !== found.place_name);
  return el("li", { class: "same" },
    el("p", {}, el("strong", { text: found.place_name || t("page.no_name") }), ` ${found.place_id}`),
    others.length ? el("p", { class: "hint", text: t("page.same_also", { names: others.join(", ") }) }) : null,
    el("p", {}, el("span", { class: found.why === "link" ? "badge badge-ready" : "badge",
      text: found.why === "link" ? t("page.same_link") : t("page.same_name", { score: found.score }) }),
      ` ${found.area || ""} · ${photos}`),
    link ? el("p", { class: "row" },
      el("a", { href: link, target: "_blank", rel: "noopener noreferrer", text: t("page.same_open") }),
      el("button", { type: "button", class: "small", text: t("page.same_use_link"),
        onclick: () => { $("f-maps").value = link; formChanged(); $("f-maps").focus(); } })) : null);
}

async function searchSame() {
  const box = $("same-results");
  const v = formValues();
  const query = new URLSearchParams();
  for (const name of [v.place_name, ...v.place_name_alt].filter(Boolean)) query.append("q", name);
  if (v.google_maps_url) query.append("maps", v.google_maps_url);
  box.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
  try {
    const found = (await api(`/api/places?${query}`)).places;
    box.replaceChildren(found.length ? el("ul", { class: "same-list" }, ...found.map(sameCard))
      : el("p", { class: "empty", text: t("page.same_none") }));
  } catch (e) {
    box.replaceChildren(el("p", { class: "error", text: t("page.same_failed", { reason: e.message }) }));
  }
}

function placeForm(place) {
  const form = el("form", { class: "form", novalidate: true, onsubmit: (e) => e.preventDefault() },
    el("div", { class: "form-head" },
      el("h3", { text: t("page.form_heading") }),
      el("span", { class: "hint req", text: t("page.required") })),
    field("f-name", "page.place_name", el("input", { id: "f-name", type: "text", autocomplete: "off",
      value: place.place_name ?? "" }), { required: true }),
    el("div", { id: "f-swaps", class: "row" }),
    field("f-alt", "page.place_name_alt", el("textarea", { id: "f-alt", rows: "2" }), { placeholderKey: "page.place_name_alt_hint" }),
    field("f-maps", "page.maps", el("input", { id: "f-maps", type: "url", inputmode: "url", autocomplete: "off",
      value: place.google_maps_url ?? "" }), { required: true, placeholderKey: "page.maps_hint",
      aside: el("a", { id: "f-maps-search", class: "aside-link", target: "_blank", rel: "noopener noreferrer",
        text: t("page.maps_search"), onclick: (e) => { if (e.currentTarget.getAttribute("aria-disabled") === "true") e.preventDefault(); } }) }),
    el("section", { class: "same-box" },
      el("div", { class: "label-row" },
        el("h4", { text: t("page.same_heading") }),
        el("button", { type: "button", class: "small", text: t("page.same_search"), onclick: searchSame })),
      el("div", { id: "same-results" })),
    el("div", { class: "pair" },
      field("f-area", "page.area", areaSelect(place.area), { required: true }),
      field("f-reviewer", "page.reviewer", reviewerSelect(place.cleaned_by), { required: true })),
    field("f-note", "page.note", el("textarea", { id: "f-note", rows: "2" }), { required: true, placeholderKey: "page.note_hint" }),
    el("div", { class: "form-foot" },
      el("p", { id: "verify-hint", class: "hint", text: t("page.verify_hint") }),
      el("div", { class: "actions" },
        el("button", { id: "b-verify", type: "button", class: "primary", text: t("page.verify"), onclick: () => save("verify") }),
        el("button", { type: "button", text: t("page.hold"), onclick: () => save("hold") }),
        el("button", { type: "button", class: "danger", text: t("page.reject"), onclick: () => save("reject") }),
        el("button", { type: "button", text: t("page.save_next"), onclick: () => save("next") })),
      el("div", { id: "message", class: "message", role: "status" })));
  form.querySelector("#f-alt").value = (Array.isArray(place.place_name_alt) ? place.place_name_alt : [])
    .filter((n) => typeof n === "string").join("\n");
  form.querySelector("#f-note").value = typeof place.cleaner_note === "string" ? place.cleaner_note : "";
  form.addEventListener("input", formChanged);
  form.querySelector("#f-reviewer").addEventListener("change", (e) => remember(STORE.name, e.target.value));
  return form;
}

function showMessage(text, kind = "", withReload = false) {
  $("message").className = `message ${kind}`;
  const reload = el("button", { type: "button", class: "small", text: t("page.reload"), onclick: () => openPlace(state.open, true) });
  $("message").replaceChildren(el("span", { text }), ...(withReload ? [reload] : []));
}

// --- saving ---

function decision(kind) {
  const reviewer = textOrNull($("f-reviewer").value);
  const note = formValues().cleaner_note;
  if (kind === "next") return { changes: {} };
  if (!reviewer) return { stop: "page.need_reviewer", focus: "f-reviewer" };
  if (kind === "hold" && !note) return { stop: "page.need_note", focus: "f-note" };
  const status = { verify: "verified", hold: "needs_review", reject: "rejected" }[kind];
  return { changes: { verification_status: status, cleaned_by: reviewer } };
}

function nextAfter(open) {
  const shown = visiblePlaces();
  const at = shown.findIndex((p) => p.clipId === open.clipId && p.number === open.number);
  return at >= 0 ? shown[at + 1] || null : shown[0] || null;
}

async function save(kind) {
  if (state.busy) return;
  const ask = decision(kind);
  if (ask.stop) {
    showMessage(t(ask.stop), "error");
    $(ask.focus).focus();
    return;
  }
  const open = state.open;
  const changes = { ...changedFields(), ...ask.changes };
  const next = nextAfter(open);
  state.busy = true;
  formChanged();
  showMessage(t("page.saving"));
  try {
    const answer = await api(`/api/clips/${open.clipId}/places/${open.number}`, { version: state.form.version, changes });
    const done = { clip_id: open.clipId, number: open.number, status: answer.place.verification_status };
    state.flash = { text: answer.saved ? t("page.saved", done) : t("page.not_changed", done), kind: "ok" };
    await loadList();
    if (next) {
      location.hash = `#${next.clipId}/${next.number}`;
    } else {
      state.flash.text += ` ${t("page.last")}`;
      await openPlace(open, true);
    }
  } catch (e) {
    showMessage(t("page.not_saved", { reason: e.message }), "error", e.status === 409);
  } finally {
    state.busy = false;
    if ($("b-verify")) formChanged();
  }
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
    detail.replaceChildren(el("p", { class: "empty", text: t("page.pick") }));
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
    const info = data.places[open.number - 1];
    if (!place || typeof place !== "object") throw new ApiError(404, t("review.no_place", { number: open.number, count: data.clip.fields.length }));
    state.form = data;
    detail.replaceChildren(
      el("div", { class: "detail-head" },
        el("h2", { text: t("page.place_of", { clip_id: open.clipId, number: open.number, count: data.places.length }) }),
        el("p", {}, el("span", { class: `badge badge-${info.group}`, text: t(`page.group.${info.group}`) }),
          ` ${t("page.status", { status: place.verification_status ?? "null" })}`,
          place.place_id ? ` · ${place.place_id}` : null)),
      el("div", { class: "columns" }, sourceSide(data, place, info), placeForm(place)));
    state.initial = formValues();
    formChanged();
    if (state.flash) {
      showMessage(state.flash.text, state.flash.kind);
      state.flash = null;
    }
    searchSame();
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
  renderSteps("clean");
  try {
    state.choices = await api("/api/choices");
    state.filter = GROUPS.includes(recall(STORE.filter, "all")) ? recall(STORE.filter, "all") : "all";
    fillRangeInputs();
    $("range-from").addEventListener("input", readRange);
    $("range-to").addEventListener("input", readRange);
    $("check").addEventListener("click", checkClips);
    readRange();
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
