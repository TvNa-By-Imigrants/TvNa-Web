"use strict";

// --- Step 3, Photos (stage 5d): add photos to the place files ---

const state = { places: [], filter: "all", seq: 0 };

function needsPhotos(place) {
  return !place.photos;
}

function visiblePlaces() {
  if (state.filter === "need") return state.places.filter(needsPhotos);
  if (state.filter === "ready") return state.places.filter((p) => !needsPhotos(p));
  return state.places;
}

function renderFilters() {
  const counts = {
    all: state.places.length,
    need: state.places.filter(needsPhotos).length,
    ready: state.places.filter((p) => !needsPhotos(p)).length,
  };
  $("photo-filters").replaceChildren(...["all", "need", "ready"].map((key) => el("button", {
    type: "button", class: "chip", "aria-pressed": String(state.filter === key),
    text: `${t(`photos.filter_${key}`)} (${counts[key]})`,
    onclick: () => { state.filter = key; renderList(); },
  })));
}

function placeCard(place) {
  return el("li", { class: "same" },
    el("p", {}, el("strong", { text: place.place_name || t("page.no_name") }), ` ${place.place_id}`),
    el("p", { class: "hint" }, `${place.area || ""} · ${t("page.photos_manage", { count: place.photos ?? 0 })}`),
    el("button", { type: "button", class: "small primary", text: t("page.photos_add"),
      onclick: () => openPhotoModal(place.place_id) }));
}

function renderList() {
  renderFilters();
  const places = visiblePlaces();
  $("place-list").replaceChildren(places.length
    ? el("ul", { class: "same-list" }, ...places.map(placeCard))
    : el("p", { class: "empty", text: t("photos.none") }));
}

async function loadList(query = "") {
  const seq = ++state.seq;  // ignore an older answer when someone types fast
  const box = $("place-list");
  box.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
  try {
    const url = query ? `/api/places?q=${encodeURIComponent(query)}` : "/api/places/all";
    const places = (await api(url)).places;
    if (seq !== state.seq) return;
    state.places = places;
    renderList();
  } catch (e) {
    if (seq !== state.seq) return;
    box.replaceChildren(el("p", { class: "error", text: t("page.same_failed", { reason: e.message }) }));
  }
}

async function start() {
  try {
    await loadTexts();
  } catch (e) {
    showAlert(e.message);
    return;
  }
  renderSteps("photos");
  initPhotoWindow();
  $("place-search").addEventListener("input", (e) => loadList(e.target.value.trim()));
  await loadList();
  document.querySelector("main").removeAttribute("aria-busy");
}

start();
