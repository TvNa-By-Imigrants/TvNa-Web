"use strict";

// The one review page: a sidebar of clips, each taken through its current step (Clean -> Match -> Photo -> Publish).
// A clip leaves the list only once it is published. The detail pane shows only the clip's current step.

const STEP_ORDER = ["clean", "match", "photo", "publish"];
const FILTERS = ["all", "clean", "match", "photo", "publish", "rejected"];
const FORM_FIELDS = ["place_name", "place_name_alt", "area", "google_maps_url", "category", "area_description",
  "price_range", "opening_hours", "menu_items", "speaker_opinion", "cleaner_note"];
const MAPS_SEARCH = "https://www.google.com/maps/search/?api=1&query=";
const PLACE_ID_RE = /^tvna_p_[0-9a-z]+$/;
// A full Maps link carries its place code in the text (mirrors MAPS_PLACE_CODE in tvna/common.py). A short Share
// link (maps.app.goo.gl) has none, so it can't be verified - the Google link rule.
const MAPS_CODE_RE = /(?:!1s|[?&]ftid=)0x[0-9a-f]+:0x[0-9a-f]+|[?&](?:query_place_id|cid)=[^&#]+/i;
function mapsLinkStable(url) { return typeof url === "string" && MAPS_CODE_RE.test(url); }

const state = {
  choices: null, clips: [], filter: "all", showDone: false,
  openClip: null, openPlace: null, clipData: null, form: null, initial: null, busy: false, flash: null,
  viewStep: null,     // an earlier step the cleaner clicked in the rail (null = the clip's current step)
  compareAfter: null, // { clipId, placeId, number }: just picked an existing place, so show the Compare box before moving on
  photoWait: null,    // clip id: photos were added in the Photo step, so stay there until the person clicks Next
  editPhotos: null,   // the place whose photos were opened from the edit view (its count, to notice a change)
};

// --- a clip's / place's current step ---

function realId(value) {
  return typeof value === "string" && PLACE_ID_RE.test(value);
}

// The step a single place still waits on ("done" = finished or rejected).
function placeStep(place) {
  if (place.group === "rejected") return "done";
  if (place.group === "problems" || place.group === "to_review") return "clean";
  if (place.published) return "done";                 // group is "ready" (verified) from here
  if (!realId(place.place_id)) return "match";
  if (!(typeof place.photo_count === "number" && place.photo_count >= 1)) return "photo";
  return "publish";
}

// The clip's current step = the earliest step any of its places still waits on.
function clipStep(clip) {
  if (clip.error || !Array.isArray(clip.places)) return "clean";   // broken, or stage 4 not run yet
  if (clip.places.length && clip.places.every((p) => p.group === "rejected")) return "rejected";  // nothing left to publish
  const steps = new Set(clip.places.map(placeStep));
  return STEP_ORDER.find((s) => steps.has(s)) || "done";
}

function placesAt(clip, step) {
  return (clip.places || []).filter((p) => placeStep(p) === step);
}

// After adding photos the clip would jump to Publish; it stays in the Photo step until the person clicks Next.
function photoWaiting(clipId, realStep) {
  return state.photoWait === clipId && realStep === "publish";
}

// A published clip can be edited, but only while "Show done" is on (otherwise done clips stay hidden).
function editMode(summary) {
  return Boolean(summary) && clipStep(summary) === "done" && state.showDone;
}

// Places that already went past `step` (not rejected), for looking back at an earlier step.
function placesPast(clip, step) {
  const at = STEP_ORDER.indexOf(step);
  return (clip.places || []).filter((p) => {
    const now = placeStep(p);
    return p.group !== "rejected" && (now === "done" || STEP_ORDER.indexOf(now) > at);
  });
}

// --- the sidebar ---

function stepLabel(step) {
  return t(step === "publish" ? "page.step_ready" : `page.step_${step}`);
}

function visibleClips() {
  return state.clips.filter((c) => {
    const step = clipStep(c);
    if (step === "done") return state.showDone;
    if (step === "rejected") return state.filter === "all" || state.filter === "rejected";
    return state.filter === "all" || state.filter === step;
  });
}

function stepCounts() {
  const counts = { all: 0, clean: 0, match: 0, photo: 0, publish: 0, done: 0, rejected: 0 };
  for (const clip of state.clips) {
    const step = clipStep(clip);
    counts[step] += 1;
    if (step !== "done") counts.all += 1;
  }
  return counts;
}

function renderFilters() {
  const counts = stepCounts();
  $("filters").replaceChildren(...FILTERS.map((f) => el("button", {
    type: "button", class: "chip", "aria-pressed": String(state.filter === f),
    text: t("page.filter_count", { label: f === "all" ? t("page.step_all") : stepLabel(f), count: counts[f] }),
    onclick: () => { state.filter = f; remember(STORE.filter, f); renderList(); },
  })));
}

function clipRow(clip) {
  const step = clipStep(clip);
  const open = state.openClip === clip.clip_id;
  return el("div", { class: "clip-row", role: "button", tabindex: "0", "aria-current": open ? "true" : null,
    onclick: () => goClip(clip.clip_id),
    onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); goClip(clip.clip_id); } } },
    el("div", { class: "row1" },
      el("span", { class: "cid", text: clip.clip_id }),
      el("span", { class: `badge badge-${step === "publish" ? "publish" : step}`, text: stepLabel(step) })),
    clip.caption ? el("div", { class: "cap", text: clip.caption }) : null);
}

function renderList() {
  renderFilters();
  const clips = visibleClips();
  if (clips.length) {
    $("clips").replaceChildren(...clips.map(clipRow));
  } else {
    const anyLeft = state.clips.some((c) => clipStep(c) !== "done");
    const msg = !state.clips.length ? t("page.no_clips") : anyLeft ? t("page.list_empty") : t("page.all_done");
    $("clips").replaceChildren(el("p", { class: "empty", text: msg }));
  }
}

async function loadList() {
  state.clips = (await api("/api/clips")).clips;
  renderList();
}

// --- opening a clip ---

function goClip(clipId) {
  if (location.hash === `#${clipId}`) openClip(clipId);
  else location.hash = `#${clipId}`;
}

function parseHash() {
  const m = /^#(PP-[0-9a-z]+)$/.exec(location.hash);
  return m ? m[1] : null;
}

function summaryOf(clipId) {
  return state.clips.find((c) => c.clip_id === clipId) || null;
}

async function openClip(clipId, again = false) {
  const detail = $("detail");
  if (!clipId) {
    state.openClip = null; state.openPlace = null; state.clipData = null;
    detail.replaceChildren(el("p", { class: "empty", text: t("page.pick") }));
    renderList();
    return;
  }
  const changed = state.openClip !== clipId;
  state.openClip = clipId;
  state.viewStep = null;
  if (changed) state.openPlace = null;
  renderList();
  detail.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
  try {
    state.clipData = await api(`/api/clips/${clipId}`);
  } catch (e) {
    state.clipData = null;
    // A clip that can't be read yet (broken, or stage 4 not run): still show it with the reason.
    const summary = summaryOf(clipId);
    detail.replaceChildren(renderHead(clipId, "clean"),
      el("p", { class: "error", role: "alert", text: (summary && summary.error) || e.message }));
    return;
  }
  renderDetail(!again);
}

function clipTitle(clipId) {
  const first = state.clipData && state.clipData.clip.fields && state.clipData.clip.fields[0];
  const name = first && typeof first === "object" ? textOrNull(first.place_name) : null;
  return name ? `${clipId} · ${name}` : clipId;
}

function showStep(step) {
  state.viewStep = step;
  renderDetail(true);
}

function renderHead(clipId, step, shown = step) {
  const at = step === "done" ? STEP_ORDER.length : STEP_ORDER.indexOf(step);
  const rail = el("ol", { class: "step-rail" }, ...STEP_ORDER.map((s, i) => {
    const cls = s === shown ? "cur" : (at > i ? "ok" : null);
    const text = `${i + 1} ${t(`page.step_${s}`)}`;
    const dot = i <= at && s !== shown
      ? el("button", { type: "button", class: "dot", text, onclick: () => showStep(s === step ? null : s) })
      : el("span", { class: "dot", text });
    return el("li", { class: cls }, dot);
  }));
  return el("div", { class: "detail-head" }, el("div", {}, el("h2", { text: clipTitle(clipId) }), rail));
}

// Looking back at a step the clip already passed: a read-only list and a way back.
function passedBody(summary, shown) {
  const error = el("p", { class: "error", role: "alert", hidden: true });
  const action = (p) => {
    if (shown === "clean" && !p.published) {
      return el("button", { type: "button", class: "small", text: t("page.reopen"), onclick: () => reopenPlace(p.number, error) });
    }
    if (shown === "photo" && p.place_published) return el("span", { class: "hint", text: t("page.photo_in_match") });
    if (shown === "photo" && realId(p.place_id)) {
      return el("button", { type: "button", class: "small", text: t("page.photo_manage"), onclick: () => openPhotoModal(p.place_id) });
    }
    if (shown === "match" && realId(p.place_id)) {
      return el("button", { type: "button", class: "small", text: t("page.match_reedit"),
        onclick: () => { state.compareAfter = { clipId: state.openClip, placeId: p.place_id, number: p.number }; renderDetail(true); } });
    }
    return null;
  };
  return el("div", {},
    el("p", { class: "hint", text: t("page.step_passed") }),
    el("ul", { class: "mini-places" }, ...placesPast(summary, shown).map((p) => el("li", {},
      el("span", { class: "place-name", text: `${p.number}. ${p.place_name || t("page.no_name")}${realId(p.place_id) ? ` · ${p.place_id}` : ""}` }),
      action(p)))),
    error,
    el("div", { class: "actions" }, el("button", { type: "button", text: t("page.step_back_current"), onclick: () => showStep(null) })));
}

function renderDetail(focus = false) {
  const detail = $("detail");
  const summary = summaryOf(state.openClip);
  const realStep = summary ? clipStep(summary) : "clean";
  if (state.photoWait && !photoWaiting(state.openClip, realStep) && realStep !== "photo") state.photoWait = null;
  const step = photoWaiting(state.openClip, realStep) ? "photo" : realStep;
  if (state.compareAfter && state.compareAfter.clipId !== state.openClip) state.compareAfter = null;
  const shown = summary && state.viewStep && STEP_ORDER.indexOf(state.viewStep) < (step === "done" ? STEP_ORDER.length : STEP_ORDER.indexOf(step))
    ? state.viewStep : step;
  const body = state.compareAfter ? compareAfterBody()
    : shown !== step ? passedBody(summary, shown)
    : step === "rejected" ? rejectedBody()
    : step === "clean" ? cleanBody(summary)
    : step === "match" ? matchBody(summary)
    : step === "photo" ? photoBody(summary)
    : step === "publish" ? publishBody(summary)
    : editMode(summary) ? editBody(summary)
    : el("p", { class: "ok", text: t("page.clip_done") });
  detail.replaceChildren(renderHead(state.openClip, step, shown), body);
  if (state.flash) { showMessage(state.flash.text, state.flash.kind); state.flash = null; }
  if (focus) detail.focus();
}

// --- a rejected clip: why, and a way back ---

async function reopenPlace(number, error) {
  if (state.busy) return;
  state.busy = true;
  error.hidden = true;
  try {
    await api(`/api/clips/${state.openClip}/places/${number}`,
      { version: state.clipData.version, changes: { verification_status: "needs_review" } });
    await loadList();
    state.busy = false;                // the Clean form's Verify button must be drawn enabled
    await openClip(state.openClip, true);
  } catch (e) {
    error.textContent = t("page.not_saved", { reason: e.message });
    error.hidden = false;
  } finally {
    state.busy = false;
  }
}

function rejectedBody() {
  const error = el("p", { class: "error", role: "alert", hidden: true });
  const rows = state.clipData.clip.fields.map((place, i) => ({ place, number: i + 1 }))
    .filter(({ place }) => place && place.verification_status === "rejected");
  return el("div", {}, ...rows.map(({ place, number }) => el("div", { class: "notice" },
    el("p", { text: t("page.rejected_place", { number, name: textOrNull(place.place_name) || t("page.no_name"),
      note: textOrNull(place.cleaner_note) || t("page.no_note") }) }),
    el("div", { class: "actions" }, el("button", { type: "button", text: t("page.unreject"),
      onclick: () => reopenPlace(number, error) })))), error);
}

// --- the Clean step (5b) ---

function activeCleanPlace(summary) {
  const todo = placesAt(summary, "clean").map((p) => p.number);
  if (state.openPlace && state.openPlace.clipId === state.openClip && todo.includes(state.openPlace.number)) {
    return state.openPlace.number;
  }
  return todo[0] ?? null;
}

function cleanBody(summary) {
  if (!summary || summary.error) return el("p", { class: "error", text: (summary && summary.error) || t("page.pick") });
  if (!Array.isArray(summary.places)) return el("p", { class: "notice", text: t("page.not_stage4") });
  const todo = placesAt(summary, "clean");
  if (!todo.length) return el("p", { class: "ok", text: t("page.clean_all") });
  const active = activeCleanPlace(summary);
  state.openPlace = { clipId: state.openClip, number: active };
  const list = el("ul", { class: "mini-places" }, ...todo.map((p) => el("li", {},
    el("a", { class: "place-link", href: `#${state.openClip}`, "aria-current": p.number === active ? "true" : null,
      onclick: (e) => { e.preventDefault(); state.openPlace = { clipId: state.openClip, number: p.number }; renderDetail(); },
      text: `${p.number}. ${p.place_name || t("page.no_name")}` }))));
  const place = state.clipData.clip.fields[active - 1];
  const info = state.clipData.places[active - 1];
  if (!place || typeof place !== "object") {
    return el("div", {}, list, el("p", { class: "error", text: t("review.no_place", { number: active, count: state.clipData.clip.fields.length }) }));
  }
  state.form = state.clipData;
  const columns = el("div", { class: "columns" }, sourceSide(state.clipData, place, info), placeForm(place));
  // The form ids exist only once this tree is attached to the page, so read them after the detail is rendered.
  queueMicrotask(() => { if (!$("f-name")) return; state.initial = formValues(); formChanged(); });
  return el("div", {}, list, columns);
}

// --- one place: what the video says (ported from the Clean page) ---

function lines(value) { return value.split("\n").map((l) => l.trim()).filter(Boolean); }

// The other names are typed in one box, separated by commas.
function commaList(value) { return value.split(",").map((n) => n.trim()).filter(Boolean); }

// A list field typed one item per line; nothing typed = null (the team rule), not [].
function listOrNull(text) {
  const items = lines(text);
  return items.length ? items : null;
}

// The ticked categories; none ticked = null.
function categoryOrNull(values) {
  const kept = values.filter((v) => typeof v === "string" && v);
  return kept.length ? kept : null;
}

function section(title, ...kids) { return el("section", { class: "block" }, el("h3", { text: title }), ...kids); }

function transcript(segments) {
  if (!segments.length) return el("p", { class: "empty", text: t("page.no_transcript") });
  return el("p", { class: "panel", text: segments.map((s) => s.text).join(" ") });
}

const FILL_LABELS = { area: "page.area", google_maps_url: "page.maps" };

function toFill(info) {
  const fields = Array.isArray(info.to_fill) ? info.to_fill : [];
  return [
    fields.length ? el("div", {}, el("h4", { text: t("page.to_fill") }),
      el("ul", {}, ...fields.map((f) => el("li", { text: t(FILL_LABELS[f]) })))) : null,
    info.held_back ? el("p", { text: t("page.held_back", { note: info.held_back }) }) : null,
    info.to_fill && !fields.length && !info.held_back ? el("p", { text: t("page.all_filled") }) : null,
  ].filter(Boolean);
}

function workBlock(info, flags) {
  const known = flags.filter((f) => typeof f === "string");
  const steps = [...toFill(info), known.length ? el("div", {}, el("h4", { text: t("page.flags") }), flagList(known)) : null]
    .filter(Boolean);
  return section(t("page.work"),
    info.problems.length ? problemList(info.problems) : null,
    steps.length ? el("div", { class: "panel work" }, ...steps) : null);
}

function flagList(flags) {
  return el("dl", { class: "flags" }, ...flags.map((flag) => el("div", {},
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
    workBlock(info, Array.isArray(place.flags) ? place.flags : []),
    el("div", { class: "block form" }, noteField(place, false), formFoot(false)),
    section(t("page.caption"), el("p", { class: "caption", text: textOrNull(source.caption) || t("page.no_caption") })),
    section(t("page.transcript"), transcript(data.segments || [])));
}

// --- one place: the form (ported from the Clean page) ---

// The form fields each flag asks the person to check (shown as a yellow *).
const FLAG_FIELDS = {
  no_place_name: ["f-name"], name_is_tag: ["f-name"], name_from_caption: ["f-name"], asr_spelling_or_uncertain_name: ["f-name"],
  evidence_not_found_in_transcript: ["f-name"], area_not_in_areas_list: ["f-area"],
  low_confidence_field: ["f-category", "f-price", "f-area"],
};
let flaggedFields = new Set();

function field(id, labelKey, control, { required = false, placeholderKey = null, aside = null } = {}) {
  if (placeholderKey) control.placeholder = t(placeholderKey);
  return el("div", { class: "field" },
    el("div", { class: "label-row" },
      el("label", { for: id }, t(labelKey), required ? el("span", { class: "req", "aria-hidden": "true", text: " *" }) : null,
        flaggedFields.has(id) ? el("span", { class: "check", title: t("page.check_field"), text: " *" }) : null),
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

// A drop-down of tick boxes for the category list (none ticked = null). The current values stay first, so a save
// with no change does not reorder them.
function categoryPicker(value) {
  const list = Array.isArray(value) ? value : typeof value === "string" && value ? [value] : [];
  const picked = [...new Set(list.filter((v) => typeof v === "string" && v))];
  const known = state.choices.categories;
  const order = [...picked, ...known.filter((c) => !picked.includes(c))];
  const tags = (names) => names.length ? names.map((n) => el("span", { class: "tag", text: n }))
    : [el("span", { class: "hint", text: t("page.category_none") })];
  const showTags = (details) => details.querySelector("summary")
    .replaceChildren(...tags([...details.querySelectorAll("input:checked")].map((input) => input.value)));
  return el("details", { id: "f-category", class: "pick", onchange: (e) => showTags(e.currentTarget) },
    el("summary", {}, ...tags(picked)),
    el("div", { class: "ticks" }, ...order.map((c) =>
      el("label", { class: "tick" }, el("input", { type: "checkbox", value: c, checked: picked.includes(c) }), c))));
}

function categoriesValue() {
  const box = $("f-category");
  if (!box) return null;
  return categoryOrNull([...box.querySelectorAll("input:checked")].map((input) => input.value));
}

function formValues() {
  return {
    place_name: textOrNull($("f-name").value),
    place_name_alt: commaList($("f-alt").value),
    area: textOrNull($("f-area").value),
    google_maps_url: textOrNull($("f-maps").value),
    category: categoriesValue(),
    area_description: textOrNull($("f-desc").value),
    price_range: textOrNull($("f-price").value),
    opening_hours: textOrNull($("f-hours").value),
    menu_items: listOrNull($("f-menu").value),
    speaker_opinion: textOrNull($("f-opinion").value),
    cleaner_note: textOrNull($("f-note").value),
  };
}

function changedFields() {
  const now = formValues();
  return Object.fromEntries(FORM_FIELDS.filter((k) => JSON.stringify(now[k]) !== JSON.stringify(state.initial[k])).map((k) => [k, now[k]]));
}

function readyToVerify() {
  const v = formValues();
  const district = state.choices.areas.some((a) => a.district === v.area);
  return Boolean(v.place_name && district && mapsLinkStable(v.google_maps_url) && $("f-reviewer").value);
}

function formChanged() {
  if (!$("f-name")) return;
  const name = textOrNull($("f-name").value);
  const maps = $("f-maps-search");
  if (maps) {
    maps.href = name ? MAPS_SEARCH + encodeURIComponent(name) : "#";
    maps.setAttribute("aria-disabled", String(!name));
  }
  const warn = $("f-maps-warn");
  if (warn) {
    const url = textOrNull($("f-maps").value);
    warn.hidden = !url || mapsLinkStable(url);   // shown only for a non-empty link with no place code
  }
  if ($("b-verify")) $("b-verify").disabled = state.busy || !readyToVerify();   // the edit form has no Verify button
}

function noteField(place, edit) {
  const box = field("f-note", "page.note", el("textarea", { id: "f-note", rows: edit ? "2" : "1" }), { required: !edit, placeholderKey: "page.note_hint" });
  box.querySelector("#f-note").value = typeof place.cleaner_note === "string" ? place.cleaner_note : "";
  return box;
}

// The buttons: Save and publish on the edit page; Verify, Reject and Save and next on the Clean page.
function formFoot(edit) {
  return el("div", { class: edit ? "form-foot" : "clean-foot" },
    el("div", { class: "actions" }, ...(edit
      ? [el("button", { id: "b-save-publish", type: "button", class: "primary", text: t("page.save_publish"),
        onclick: saveAndPublish })]
      : [el("button", { id: "b-verify", type: "button", class: "primary", text: t("page.verify"), onclick: () => save("verify") }),
        el("button", { type: "button", class: "danger", text: t("page.reject"), onclick: () => save("reject") }),
        el("button", { type: "button", text: t("page.save_next"), onclick: () => save("next") })])),
    el("div", { id: "message", class: "message", role: "status" }));
}

function placeForm(place, mode = "clean") {
  const edit = mode === "edit";
  flaggedFields = new Set((Array.isArray(place.flags) ? place.flags : []).flatMap((f) => FLAG_FIELDS[f] ?? []));
  const form = el("form", { class: "form", novalidate: true, onsubmit: (e) => e.preventDefault() },
    el("div", { class: "form-head" },
      el("h3", { text: t(edit ? "page.edit_heading" : "page.form_heading") }),
      edit ? null : el("span", { class: "hint req", text: t("page.required") }),
      edit ? null : field("f-reviewer", "page.reviewer", reviewerSelect(place.cleaned_by), { required: true })),
    el("div", { class: "line" },
      field("f-name", "page.place_name", el("input", { id: "f-name", type: "text", autocomplete: "off",
        value: place.place_name ?? "" }), { required: !edit }),
      field("f-alt", "page.place_name_alt", el("input", { id: "f-alt", type: "text", autocomplete: "off" }),
        { placeholderKey: "page.place_name_alt_hint" })),
    el("div", { class: "line" },
      field("f-maps", "page.maps", el("input", { id: "f-maps", type: "url", inputmode: "url", autocomplete: "off",
        value: place.google_maps_url ?? "" }), { required: !edit, placeholderKey: "page.maps_hint",
        aside: el("a", { id: "f-maps-search", class: "aside-link", target: "_blank", rel: "noopener noreferrer",
          text: t("page.maps_search"), onclick: (e) => { if (e.currentTarget.getAttribute("aria-disabled") === "true") e.preventDefault(); } }) }),
      field("f-area", "page.area", areaSelect(place.area), { required: !edit })),
    field("f-category", "page.category", categoryPicker(place.category)),
    el("div", { class: "pair" },
      field("f-price", "page.price_range", el("input", { id: "f-price", type: "text", autocomplete: "off" }),
        { placeholderKey: "page.price_range_hint" }),
      field("f-hours", "page.opening_hours", el("input", { id: "f-hours", type: "text", autocomplete: "off" }),
        { placeholderKey: "page.opening_hours_hint" })),
    field("f-menu", "page.menu_items", el("textarea", { id: "f-menu", rows: "3" }), { placeholderKey: "page.menu_items_hint" }),
    field("f-opinion", "page.speaker_opinion", el("textarea", { id: "f-opinion", rows: "2" }), { placeholderKey: "page.speaker_opinion_hint" }),
    field("f-desc", "page.area_description", el("textarea", { id: "f-desc", rows: "2" }), { placeholderKey: "page.area_description_hint" }),
    ...(edit ? [noteField(place, true), formFoot(true)] : []));
  form.querySelector("#f-alt").value = (Array.isArray(place.place_name_alt) ? place.place_name_alt : [])
    .filter((n) => typeof n === "string").join(", ");
  form.querySelector("#f-desc").value = typeof place.area_description === "string" ? place.area_description : "";
  form.querySelector("#f-price").value = typeof place.price_range === "string" ? place.price_range : "";
  form.querySelector("#f-hours").value = typeof place.opening_hours === "string" ? place.opening_hours : "";
  form.querySelector("#f-menu").value = (Array.isArray(place.menu_items) ? place.menu_items : [])
    .filter((n) => typeof n === "string").join("\n");
  form.querySelector("#f-opinion").value = typeof place.speaker_opinion === "string" ? place.speaker_opinion : "";
  form.querySelector("#f-maps").closest(".field").append(
    el("p", { id: "f-maps-warn", class: "field-warn", hidden: true, text: t("page.maps_bad") }));
  form.addEventListener("input", formChanged);
  const reviewer = form.querySelector("#f-reviewer");
  if (reviewer) reviewer.addEventListener("change", (e) => remember(STORE.name, e.target.value));
  return form;
}

function showMessage(text, kind = "", withReload = false) {
  const box = $("message");
  if (!box) return;
  box.className = `message ${kind}`;
  const reload = el("button", { type: "button", class: "small", text: t("page.reload"), onclick: () => openClip(state.openClip, true) });
  box.replaceChildren(el("span", { text }), ...(withReload ? [reload] : []));
}

// --- saving a Clean decision ---

function decision(kind) {
  const reviewer = textOrNull($("f-reviewer").value);
  const note = formValues().cleaner_note;
  if (kind === "next") return { changes: {} };
  if (!reviewer) return { stop: "page.need_reviewer", focus: "f-reviewer" };
  if (kind === "reject" && !note) return { stop: "page.need_reject_note", focus: "f-note" };
  const status = { verify: "verified", reject: "rejected" }[kind];
  return { changes: { verification_status: status, cleaned_by: reviewer } };
}

// The next clip to open once this one leaves the Clean list.
function nextCleanClip() {
  const order = visibleClips().map((c) => c.clip_id);
  const at = order.indexOf(state.openClip);
  return order[at + 1] || order.find((id) => id !== state.openClip) || null;
}

async function save(kind) {
  if (state.busy) return;
  const ask = decision(kind);
  if (ask.stop) { showMessage(t(ask.stop), "error"); $(ask.focus).focus(); return; }
  const open = state.openPlace;
  const changes = { ...changedFields(), ...ask.changes };
  state.busy = true;
  formChanged();
  showMessage(t("page.saving"));
  try {
    const answer = await api(`/api/clips/${open.clipId}/places/${open.number}`, { version: state.form.version, changes });
    const done = { clip_id: open.clipId, number: open.number, status: answer.place.verification_status };
    state.flash = { text: answer.saved ? t("page.saved", done) : t("page.not_changed", done), kind: "ok" };
    await loadList();
    state.busy = false;                                // the next step's buttons are drawn enabled
    const summary = summaryOf(open.clipId);
    const step = summary ? clipStep(summary) : null;
    if (step === "clean" || step === "match" || step === "photo" || step === "publish") {
      await openClip(open.clipId, true);               // stay on this clip: next place, or its next step
    } else {
      const next = nextCleanClip();                    // clip is rejected or done: move on
      if (next && next !== open.clipId) { goClip(next); }
      else { state.flash.text += ` ${t("page.last")}`; await openClip(open.clipId, true); }
    }
  } catch (e) {
    showMessage(t("page.not_saved", { reason: e.message }), "error", e.status === 409);
  } finally {
    state.busy = false;
    formChanged();
  }
}

// --- editing a published clip (Show done on): save, then rebuild the website ---

function publishedPlaces(summary) {
  return (summary.places || []).filter((p) => placeStep(p) === "done" && p.published);
}

function activeEditPlace(summary) {
  const done = publishedPlaces(summary).map((p) => p.number);
  if (state.openPlace && state.openPlace.clipId === state.openClip && done.includes(state.openPlace.number)) {
    return state.openPlace.number;
  }
  return done[0] ?? null;
}

function editMessage(text, kind = "", retry = false) {
  const box = $("message");
  if (!box) return;
  box.className = `message ${kind}`;
  box.replaceChildren(el("span", { text }),
    ...(retry ? [el("button", { type: "button", class: "small", text: t("page.retry_publish"), onclick: retryPublish })] : []));
}

// Publishes only the open clip. The build can take up to 180 s; a 409 "busy" or a slow build is shown with a Retry button.
async function publishSaved() {
  try {
    const answer = await api("/api/publish", { clips: [state.openClip] });
    if (!answer.ok) {
      editMessage(t("page.publish_not_rebuilt", { reason: answer.error || "" }), "error", true);
      return false;
    }
    await loadList();
    const summary = summaryOf(state.openClip);
    if (summary && clipStep(summary) === "publish") {
      editMessage(t("page.publish_not_rebuilt", { reason: t("page.publish_left") }), "error", true);
      return false;
    }
    state.flash = { text: t("page.saved_published"), kind: "ok" };
    return true;
  } catch (e) {
    editMessage(t("page.publish_not_rebuilt", { reason: e.message }), "error", true);
    return false;
  }
}

async function saveAndPublish() {
  if (state.busy || !state.openPlace) return;
  const open = state.openPlace;
  state.busy = true;
  const button = $("b-save-publish");
  if (button) button.disabled = true;
  editMessage(t("page.saving"));
  let published = false;
  try {
    const answer = await api(`/api/clips/${open.clipId}/places/${open.number}`,
      { version: state.clipData.version, changes: changedFields() });
    state.clipData.version = answer.version;
    state.initial = formValues();        // what is saved now: the next save sends only real changes
    editMessage(t("page.publishing"));
    published = await publishSaved();
  } catch (e) {
    showMessage(t("page.not_saved", { reason: e.message }), "error", e.status === 409);
  } finally {
    state.busy = false;
    if (button) button.disabled = false;
    formChanged();
  }
  if (published) await openClip(open.clipId, true);
}

async function retryPublish() {
  if (state.busy) return;
  state.busy = true;
  const button = $("b-save-publish");
  if (button) button.disabled = true;
  editMessage(t("page.publishing"));
  let published = false;
  try { published = await publishSaved(); }
  finally {
    state.busy = false;
    if (button) button.disabled = false;
    formChanged();
  }
  if (published) await openClip(state.openClip, true);
}

async function publishAfterPhotos() {
  if (state.busy) return;
  state.busy = true;
  editMessage(t("page.publishing"));
  let published = false;
  try { published = await publishSaved(); }
  finally { state.busy = false; }
  if (published) await openClip(state.openClip, true);
}

function openEditPhotos(placeId) {
  if (!placeId) return;
  const place = (summaryOf(state.openClip)?.places || []).find((p) => p.place_id === placeId);
  state.editPhotos = { placeId, count: place ? place.photo_count : null };
  openPhotoModal(placeId);
}

function editBody(summary) {
  if (!summary || summary.error) return el("p", { class: "error", text: (summary && summary.error) || t("page.pick") });
  if (!Array.isArray(summary.places)) return el("p", { class: "notice", text: t("page.not_stage4") });
  const done = publishedPlaces(summary);
  if (!done.length) return el("p", { class: "ok", text: t("page.clip_done") });
  const active = activeEditPlace(summary);
  state.openPlace = { clipId: state.openClip, number: active };
  const list = el("ul", { class: "mini-places" }, ...done.map((p) => el("li", {},
    el("a", { class: "place-link", href: `#${state.openClip}`, "aria-current": p.number === active ? "true" : null,
      onclick: (e) => { e.preventDefault(); state.openPlace = { clipId: state.openClip, number: p.number }; renderDetail(); },
      text: `${p.number}. ${p.place_name || t("page.no_name")}` }),
    el("span", { class: "hint", text: p.place_id }))));
  const place = state.clipData.clip.fields[active - 1];
  const info = state.clipData.places[active - 1] || { problems: [] };
  if (!place || typeof place !== "object") {
    return el("div", {}, list, el("p", { class: "error",
      text: t("review.no_place", { number: active, count: state.clipData.clip.fields.length }) }));
  }
  state.form = state.clipData;
  const side = el("div", { class: "source" },
    section(t("page.published_edit"), el("p", { class: "notice", text: t("page.edit_hint") })),
    el("div", { class: "row" }, el("button", { type: "button", class: "small", text: t("page.manage_photos"),
      onclick: () => openEditPhotos(info.place_id) })),
    section(t("page.problems"), problemList(info.problems)));
  // The form ids exist only once this tree is attached to the page, so read them after the detail is rendered.
  queueMicrotask(() => { if (!$("f-name")) return; state.initial = formValues(); formChanged(); });
  return el("div", {}, el("p", { class: "notice", text: t("page.edit_todo", { count: done.length }) }), list,
    el("div", { class: "columns" }, side, placeForm(place, "edit")));
}

// --- the Match step (5c): give each verified place a place_id ---

function activeMatchPlace(summary) {
  const todo = placesAt(summary, "match").map((p) => p.number);
  if (state.openPlace && state.openPlace.clipId === state.openClip && todo.includes(state.openPlace.number)) {
    return state.openPlace.number;
  }
  return todo[0] ?? null;
}

function matchMessage(text, kind = "", withReload = false) {
  const box = $("match-message");
  if (!box) return;
  box.className = `message ${kind}`;
  const reload = el("button", { type: "button", class: "small", text: t("page.reload"), onclick: () => openClip(state.openClip, true) });
  box.replaceChildren(el("span", { text }), ...(withReload ? [reload] : []));
}

function matchCard(found) {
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
      text: t("page.match_use_id", { place_id: found.place_id }), onclick: () => chooseMatch(found.place_id) }));
}

async function searchMatch() {
  const box = $("match-results");
  if (!box) return;
  const place = state.clipData.clip.fields[state.openPlace.number - 1];
  const names = [place.place_name, ...(Array.isArray(place.place_name_alt) ? place.place_name_alt : [])]
    .filter((n) => typeof n === "string" && n.trim());
  const query = new URLSearchParams();
  for (const name of names) query.append("q", name);
  if (typeof place.google_maps_url === "string" && place.google_maps_url.trim()) query.append("maps", place.google_maps_url);
  box.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
  try {
    const found = (await api(`/api/places?${query}`)).places;
    box.replaceChildren(found.length ? el("ul", { class: "same-list" }, ...found.map(matchCard))
      : el("p", { class: "empty", text: t("page.match_same_none") }));
  } catch (e) {
    box.replaceChildren(el("p", { class: "error", text: t("page.same_failed", { reason: e.message }) }));
  }
}

async function matchSave(suffix, body) {
  if (state.busy || !state.openPlace) return;
  const open = state.openPlace;
  state.busy = true;
  matchMessage(t("page.match_saving"));
  try {
    const answer = await api(`/api/clips/${open.clipId}/places/${open.number}/${suffix}`, { version: state.clipData.version, ...body });
    state.flash = { text: t("page.match_saved", { clip_id: open.clipId, number: open.number, place_id: answer.place_id }), kind: "ok" };
    if (suffix === "place-id") state.compareAfter = { clipId: open.clipId, placeId: answer.place_id, number: open.number };
    await loadList();
    state.busy = false;                  // the next step's buttons are drawn enabled
    await openClip(open.clipId, true);   // reopen: the clip moves itself to its next step (another match, or Photo)
  } catch (e) {
    state.busy = false;
    matchMessage(t("page.match_choice_failed", { reason: e.message }), "error", e.status === 409);
    return;
  }
  state.busy = false;
}

function chooseMatch(placeId) { matchSave("place-id", { place_id: placeId }); }
function createNewPlace() { matchSave("new-place", {}); }

function matchBody(summary) {
  const todo = placesAt(summary, "match");
  if (!todo.length) return el("p", { class: "ok", text: t("page.match_all_done") });
  const active = activeMatchPlace(summary);
  state.openPlace = { clipId: state.openClip, number: active };
  const list = el("ul", { class: "mini-places" }, ...todo.map((p) => el("li", {},
    el("a", { class: "place-link", href: `#${state.openClip}`, "aria-current": p.number === active ? "true" : null,
      onclick: (e) => { e.preventDefault(); state.openPlace = { clipId: state.openClip, number: p.number }; renderDetail(); },
      text: `${p.number}. ${p.place_name || t("page.no_name")}` }))));
  const place = state.clipData.clip.fields[active - 1];
  const maps = typeof place.google_maps_url === "string" && place.google_maps_url.startsWith("https://") ? place.google_maps_url : null;
  const alts = (Array.isArray(place.place_name_alt) ? place.place_name_alt : []).filter((n) => typeof n === "string" && n.trim());
  queueMicrotask(() => { if ($("match-results")) searchMatch(); });
  return el("div", {},
    el("p", { class: "panel", text: t("page.match_todo", { count: todo.length }) }), list,
    el("div", { class: "detail-head" }, el("div", {},
      el("h3", {}, el("strong", { text: place.place_name || t("page.no_name") }), place.area ? ` · ${place.area}` : null),
      alts.length ? el("p", { class: "hint", text: t("page.same_also", { names: alts.join(", ") }) }) : null,
      maps ? el("p", {}, el("a", { href: maps, target: "_blank", rel: "noopener noreferrer", text: t("page.same_open") })) : null)),
    el("p", { class: "hint", text: t("page.match_intro") }),
    el("section", { class: "same-box" }, el("h4", { text: t("page.match_same_heading") }), el("div", { id: "match-results" })),
    el("div", { class: "decide row" },
      el("button", { type: "button", class: "small", disabled: state.busy, text: t("page.match_search_again"), onclick: searchMatch }),
      el("button", { type: "button", class: "small primary", disabled: state.busy, text: t("page.match_is_new"), onclick: createNewPlace })),
    el("div", { id: "match-message", class: "message", role: "status" }));
}

// --- the Photo step (5d): each matched place needs at least one photo ---

function photoBody(summary) {
  const need = placesAt(summary, "photo");
  const waiting = state.photoWait === state.openClip;
  // After adding photos the places stay listed (so more can be added) until the person clicks Next.
  const shown = waiting ? (summary.places || []).filter((p) => !p.place_published && ["photo", "publish"].includes(placeStep(p))) : need;
  if (!shown.length) return el("p", { class: "ok", text: t("page.photo_all") });
  return el("div", {},
    need.length ? el("p", { class: "notice", text: t("page.photo_todo", { count: need.length }) }) : el("p", { class: "ok", text: t("page.photo_all") }),
    el("ul", { class: "mini-places" }, ...shown.map((p) => el("li", {},
      el("span", { class: "place-name", text: `${p.number}. ${p.place_name || t("page.no_name")} · ${p.place_id}` }),
      el("button", { type: "button", class: need.includes(p) ? "small primary" : "small", text: t("page.photo_manage"),
        onclick: () => { state.photoWait = state.openClip; openPhotoModal(p.place_id); } })))),
    waiting && !need.length
      ? el("div", { class: "actions" }, el("button", { type: "button", class: "primary", text: t("page.photo_next"),
        onclick: () => { state.photoWait = null; renderDetail(true); } }))
      : null);
}

// Called by the photo window when it closes: the clip may now have enough photos to publish.
async function onPhotosChanged(placeId, count) {
  if (!state.openClip) return;
  const box = compares[placeId];
  if (box && $(`cmp-${placeId}`)) { await compareLoadPhotos(box); return; }   // the Compare box keeps its unsaved edits
  const watch = state.editPhotos;
  state.editPhotos = null;
  if (!watch || watch.placeId !== placeId) { await showPhotoCount(placeId, count); return; }
  await loadList();
  if (!state.openClip) return;
  // Photos of a published place: a change needs a rebuild of the website (same as Save and publish).
  const now = (summaryOf(state.openClip)?.places || []).find((p) => p.place_id === placeId);
  const changed = now && now.photo_count !== watch.count;
  await openClip(state.openClip, true);
  if (changed) await publishAfterPhotos();
}

// The full list takes seconds, so draw the new count first and redraw only if the server disagrees.
async function showPhotoCount(placeId, count) {
  const clipId = state.openClip;
  if (typeof count === "number") {
    state.clips.flatMap((c) => c.places || []).filter((p) => p.place_id === placeId)
      .forEach((p) => { p.photo_count = count; });
  }
  state.viewStep = null;
  renderList();
  renderDetail();
  const drawn = JSON.stringify(summaryOf(clipId));
  await loadList();
  if (state.openClip === clipId && JSON.stringify(summaryOf(clipId)) !== drawn) renderDetail();
}

// --- the Publish step (6): build the whole website dataset ---

function publishMessage(text, kind = "") {
  const box = $("publish-message");
  if (!box) return;
  box.className = `message ${kind}`;
  box.replaceChildren(el("span", { text }));
}

function previewCard(item, error) {
  const name = item.place_name || t("page.no_name");
  const photo = Array.isArray(item.photos) && item.photos[0] && typeof item.photos[0].url === "string" ? item.photos[0].url : null;
  const link = typeof item.google_maps_url === "string" && item.google_maps_url.startsWith("https://") ? item.google_maps_url : null;
  const opinion = (Array.isArray(item.mentions) ? item.mentions : [])
    .filter((m) => m && m.clip_id === state.openClip && m.speaker_opinion).map((m) => m.speaker_opinion).join("; ");
  const joined = (values) => (Array.isArray(values) && values.length ? values.join(" · ") : null);
  return el("article", { class: "preview-card" },
    photo ? el("img", { class: "preview-photo", src: photo, alt: name, loading: "lazy" })
      : el("div", { class: "preview-photo empty", text: t("page.preview_no_photo") }),
    el("div", { class: "preview-body" },
      el("div", { class: "preview-head" }, el("h4", { text: name }), el("span", { class: "hint", text: item.place_id })),
      item.area ? el("p", { class: "hint", text: item.area }) : null,
      link ? el("p", {}, el("a", { href: link, target: "_blank", rel: "noopener noreferrer", text: t("page.preview_maps") })) : null,
      joined(item.category) ? el("p", {}, el("strong", { text: `${t("page.category")}: ` }), joined(item.category)) : null,
      joined(item.price_range) ? el("p", {}, el("strong", { text: `${t("page.price_range")}: ` }), joined(item.price_range)) : null,
      joined(item.opening_hours) ? el("p", {}, el("strong", { text: `${t("page.opening_hours")}: ` }), joined(item.opening_hours)) : null,
      joined(item.menu_items) ? el("div", {}, el("strong", { text: t("page.menu_items") }),
        el("ul", { class: "preview-menu" }, ...item.menu_items.map((line) => el("li", { text: line })))) : null,
      opinion ? el("p", {}, el("strong", { text: `${t("page.speaker_opinion")}: ` }), opinion) : null,
      el("button", { type: "button", class: "small", text: t("page.preview_edit"),
        onclick: () => reopenPlace(item.numbers[0], error) })));
}

// Read-only preview of what stage 6 would publish for this clip; a failure does not block Publish.
async function loadPreview(error) {
  const box = $("publish-preview");
  if (!box) return;
  box.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
  try {
    const answer = await api(`/api/clips/${state.openClip}/preview`);
    const cards = answer.places.map((item) => previewCard(item, error));
    box.replaceChildren(...(cards.length ? cards : [el("p", { class: "empty", text: t("page.preview_empty") })]),
      ...(answer.warnings.length ? [el("div", { class: "preview-warnings" },
        el("h4", { text: t("page.preview_warnings") }),
        el("ul", { class: "problems" }, ...answer.warnings.map((w) => el("li", { text: w }))))] : []));
  } catch (e) {
    box.replaceChildren(el("p", { class: "error", text: t("page.preview_failed", { reason: e.message }) }));
  }
}

function publishBody(summary) {
  const todo = placesAt(summary, "publish");
  const error = el("p", { class: "error", role: "alert", hidden: true });
  queueMicrotask(() => { if ($("publish-preview")) loadPreview(error); });
  return el("div", {},
    el("p", { class: "notice", text: t("page.publish_todo", { count: todo.length }) }),
    el("ul", { class: "mini-places" }, ...todo.map((p) => el("li", {},
      el("span", { class: "place-name", text: `${p.number}. ${p.place_name || t("page.no_name")} · ${p.place_id}` }),
      el("span", { class: "badge badge-publish", text: t("page.step_ready") })))),
    el("section", { class: "preview" },
      el("h3", { text: t("page.preview_heading") }),
      el("p", { class: "hint", text: t("page.preview_hint") }),
      el("div", { id: "publish-preview" }),
      error),
    el("p", { class: "hint", text: t("page.publish_hint") }),
    el("div", { class: "row" },
      el("button", { type: "button", class: "primary", id: "b-publish", disabled: state.busy,
        text: t("page.publish_button"), onclick: doPublish })),
    el("div", { id: "publish-message", class: "message", role: "status" }),
    el("div", { id: "publish-report" }));
}

async function doPublish() {
  if (state.busy) return;
  const clipId = state.openClip;
  state.busy = true;
  if ($("b-publish")) $("b-publish").disabled = true;
  publishMessage(t("page.publishing"));
  try {
    const answer = await api("/api/publish", { clips: [clipId] });
    if (!answer.ok) {
      publishMessage(t("page.publish_failed", { reason: answer.error || "" }), "error");
      state.busy = false;
      if ($("b-publish")) $("b-publish").disabled = false;
      return;
    }
    await loadList();
    const summary = summaryOf(clipId);
    if (summary && clipStep(summary) === "publish") {
      // Built, but this clip's place was left out (e.g. a photo problem): stay and show the report.
      state.busy = false;
      await openClip(clipId, true);
      publishMessage(t("page.publish_left"), "error");
      if (answer.output && $("publish-report")) {
        $("publish-report").replaceChildren(el("details", {}, el("summary", { text: t("page.publish_report") }),
          el("pre", { class: "caption", text: answer.output })));
      }
    } else {
      // The clip is published and drops off; move on.
      state.flash = { text: t("page.published"), kind: "ok" };
      const next = visibleClips()[0];
      state.busy = false;
      if (next) { goClip(next.clip_id); } else { location.hash = ""; await openClip(null); }
    }
  } catch (e) {
    publishMessage(t("page.publish_failed", { reason: e.message }), "error");
    state.busy = false;
    if ($("b-publish")) $("b-publish").disabled = false;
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
  if (typeof initPhotoWindow === "function") initPhotoWindow();
  try {
    state.choices = await api("/api/choices");
    state.showDone = recall(STORE.done, false) === true;
    state.filter = FILTERS.includes(recall(STORE.filter, "all")) ? recall(STORE.filter, "all") : "all";
    $("show-done").checked = state.showDone;
    $("show-done").addEventListener("change", (e) => {
      state.showDone = e.target.checked;
      remember(STORE.done, state.showDone);
      renderList();
    });
    $("clips").replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
    await loadList();
    window.addEventListener("hashchange", () => openClip(parseHash()));
    await openClip(parseHash());
  } catch (e) {
    showAlert(e.message);
  } finally {
    document.querySelector("main").removeAttribute("aria-busy");
  }
}

start();
