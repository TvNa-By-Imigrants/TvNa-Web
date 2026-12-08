"use strict";

// --- Photo modal (stage 5d) ---

let photoModalState = {
  placeId: null,
  data: null,
  files: [],
  progress: null,
  busy: false,
};

function closePhotoModal() {
  const modal = $("photo-modal");
  if (!modal || photoModalState.busy) return;   // an upload, move or remove is still running
  modal.hidden = true;
  const { placeId, data } = photoModalState;
  photoModalState = { placeId: null, data: null, files: [], progress: null, busy: false };
  // Let the page it opened from refresh (the place may now have enough photos to move on).
  if (typeof onPhotosChanged === "function") onPhotosChanged(placeId, data ? data.count : undefined);
}

async function removePhoto(placeId, number) {
  if (photoModalState.busy) return;
  if (!confirm(t("page.photo_remove_confirm", { number }))) return;
  photoModalState.busy = true;
  renderPhotoModalBody();
  try {
    await api(`/api/places/${placeId}/photos/${number}/remove`, {});
    await loadPhotoModal(placeId);
  } catch (e) {
    photoModalState.busy = false;
    alert(t("page.photo_remove_failed", { reason: e.message }));
    renderPhotoModalBody();
  }
}

async function movePhoto(placeId, number, to) {
  if (photoModalState.busy) return;
  photoModalState.busy = true;
  renderPhotoModalBody();
  try {
    await api(`/api/places/${placeId}/photos/${number}/move`, { to });
    await loadPhotoModal(placeId);
  } catch (e) {
    photoModalState.busy = false;
    alert(t("page.photo_move_failed", { reason: e.message }));
    renderPhotoModalBody();
  }
}

function roomLeft() {
  const { data, files } = photoModalState;
  return data ? Math.max(data.max - data.count - files.length, 0) : 0;
}

function readFile(file) {
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = (e) => resolve(e.target.result);
    reader.onerror = () => resolve(null);
    reader.readAsDataURL(file);
  });
}

async function addImageFiles(list) {
  const state = photoModalState;
  const images = Array.from(list).filter((f) => f && f.type.startsWith("image/"));
  if (!images.length) return;
  const room = roomLeft();
  const take = images.slice(0, room);
  if (take.length < images.length) alert(t("page.photo_too_many", { room }));
  const urls = await Promise.all(take.map(readFile));
  state.files.push(...urls.filter(Boolean));
  if (state === photoModalState) renderPhotoModalBody();
}

function onWindowPaste(e) {
  const modal = $("photo-modal");
  if (!modal || modal.hidden) return;
  if (e.clipboardData && e.clipboardData.items) {
    const files = [];
    for (const item of e.clipboardData.items) {
      const file = item.type.startsWith("image/") ? item.getAsFile() : null;
      if (file) files.push(file);
    }
    if (files.length) {
      e.preventDefault();
      addImageFiles(files);
    }
  }
}

async function uploadPhoto(placeId) {
  if (photoModalState.busy) return;
  const credit = textOrNull($("p-credit") ? $("p-credit").value : "");
  if (!credit) {
    alert(t("page.photo_credit_needed"));
    if ($("p-credit")) $("p-credit").focus();
    return;
  }
  const sourceSelect = $("p-source");
  let source = sourceSelect ? sourceSelect.value : "Google Maps";
  if (source === "Other:") {
    const otherVal = textOrNull($("p-source-other") ? $("p-source-other").value : "");
    source = otherVal ? `Other: ${otherVal}` : "Other: Unspecified";
  }

  const urlVal = textOrNull($("p-url") ? $("p-url").value : "");
  const state = photoModalState;
  const fromFiles = state.files.length > 0;
  if (!fromFiles && !urlVal) {
    alert(t("page.photo_image_needed"));
    return;
  }

  const total = fromFiles ? state.files.length : 1;
  state.busy = true;
  for (let n = 1; n <= total; n++) {
    state.progress = { current: n, total };
    renderPhotoModalBody();
    const payload = { source, credit };
    if (fromFiles) payload.data = state.files[0];
    else payload.url = urlVal;
    try {
      await api(`/api/places/${placeId}/photos`, payload);
      if (fromFiles) state.files.shift();
    } catch (e) {
      alert(total > 1 ? t("page.photo_upload_stopped", { n, reason: e.message }) : e.message);
      break;
    }
  }
  state.progress = null;
  if (state === photoModalState) await loadPhotoModal(placeId);
}

function renderPhotoCard(placeId, photo, index) {
  const isMain = index === 1;
  return el("div", { class: `photo-card ${isMain ? "is-main" : ""}` },
    isMain ? el("span", { class: "photo-main-badge", text: t("page.photo_main_badge") }) : null,
    el("img", { class: "photo-thumb", src: photo.url, alt: photo.credit || "" }),
    el("div", { class: "photo-card-info" },
      el("span", { class: "credit", text: photo.credit || "" }),
      el("span", { class: "source", text: photo.source || "" })),
    el("div", { class: "photo-card-actions" },
      !isMain ? el("button", { type: "button", class: "small", disabled: photoModalState.busy,
        text: t("page.photo_make_main"), onclick: () => movePhoto(placeId, index, 1) }) : null,
      el("button", { type: "button", class: "small danger", disabled: photoModalState.busy,
        text: t("page.photo_remove"), onclick: () => removePhoto(placeId, index) })));
}

function uploadButtonText() {
  const { busy, progress, files } = photoModalState;
  if (busy && progress && progress.total > 1) {
    return t("page.photo_uploading_n", { done: progress.current, total: progress.total });
  }
  if (busy) return t("page.photo_uploading");
  return files.length > 1 ? t("page.photo_upload_n", { count: files.length }) : t("page.photo_upload");
}

function renderAddPhotoForm(placeId, data) {
  if (data.count >= data.max) {
    return el("p", { class: "hint", text: t("page.photo_full") });
  }

  const fileInput = el("input", {
    type: "file", id: "p-file", accept: "image/jpeg,image/png,image/webp,image/heic", multiple: true, hidden: true,
    onchange: (e) => { addImageFiles(e.target.files); e.target.value = ""; }
  });

  const dropzone = el("div", {
    class: "photo-dropzone",
    onclick: () => fileInput.click(),
    ondragover: (e) => { e.preventDefault(); dropzone.classList.add("dragover"); },
    ondragleave: () => dropzone.classList.remove("dragover"),
    ondrop: (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer && e.dataTransfer.files) addImageFiles(e.dataTransfer.files);
    }
  }, el("p", { class: "hint", text: t("page.photo_drop_hint") }), fileInput);

  const { files } = photoModalState;
  const queueBox = files.length ? el("div", { class: "photo-queue-wrap" },
    el("div", { class: "photo-queue" }, ...files.map((url, i) =>
      el("div", { class: `photo-queue-item ${i === 0 && data.count === 0 ? "is-main" : ""}` },
        i === 0 && data.count === 0 ? el("span", { class: "photo-main-badge", text: t("page.photo_queue_main") }) : null,
        el("img", { class: "photo-queue-img", src: url, alt: t("page.photo_preview") }),
        el("button", { type: "button", class: "small photo-queue-remove", disabled: photoModalState.busy,
          title: t("page.photo_queue_remove"), "aria-label": t("page.photo_queue_remove"), text: "×",
          onclick: () => { files.splice(i, 1); renderPhotoModalBody(); } })))),
    el("p", { class: "hint", text: t(data.count === 0 ? "page.photo_hint_first_main" : "page.photo_hint_after_existing") })) : null;

  const urlInput = el("input", {
    type: "url", id: "p-url", placeholder: t("page.photo_url_placeholder"), autocomplete: "off",
    oninput: () => {
      if (urlInput.value && photoModalState.files.length) {
        photoModalState.files = [];
        renderPhotoModalBody();
      }
    }
  });

  const sourceSelect = el("select", { id: "p-source", onchange: () => renderPhotoModalBody() },
    el("option", { value: "Google Maps", text: "Google Maps" }),
    el("option", { value: "Shop's own page", text: "Shop's own page" }),
    el("option", { value: "Own photo", text: "Own photo" }),
    el("option", { value: "Other:", text: "Other:" }));

  const currentSource = $("p-source") ? $("p-source").value : "Google Maps";
  sourceSelect.value = currentSource;

  const otherInput = currentSource === "Other:" ? el("input", {
    type: "text", id: "p-source-other", placeholder: t("page.photo_source_other_placeholder")
  }) : null;

  const creditInput = el("input", {
    type: "text", id: "p-credit", placeholder: t("page.photo_credit_placeholder"), required: true
  });
  if ($("p-credit")) creditInput.value = $("p-credit").value;

  const uploadBtn = el("button", {
    type: "button", class: "primary", disabled: photoModalState.busy,
    text: uploadButtonText(),
    onclick: () => uploadPhoto(placeId)
  });

  return el("div", { class: "photo-add-box" },
    el("h3", { text: t("page.photo_add_head") }),
    queueBox,
    roomLeft() > 0 ? dropzone : null,
    el("div", { class: "field" },
      el("label", { for: "p-url", text: t("page.photo_or_url") }),
      urlInput),
    el("div", { class: "pair" },
      el("div", { class: "field" },
        el("label", { for: "p-source", text: t("page.photo_source") }),
        sourceSelect,
        otherInput),
      el("div", { class: "field" },
        el("label", { for: "p-credit", text: t("page.photo_credit") }),
        creditInput)),
    el("div", { class: "row" }, uploadBtn));
}

function renderPhotoModalBody() {
  const body = $("photo-modal-body");
  if (!body) return;
  $("photo-modal-close").disabled = photoModalState.busy;
  const { placeId, data } = photoModalState;
  if (!data) {
    body.replaceChildren(el("p", { class: "hint", text: t("page.loading") }));
    return;
  }
  const isReady = data.count > 0;
  const notice = el("p", {
    class: isReady ? "ok" : "notice",
    text: `${t("page.photos_count", { count: data.count, max: data.max })} — ${isReady ? t("page.photos_ready_hint") : t("page.photos_need_hint")}`
  });

  const gallery = el("div", { class: "photo-gallery" },
    ...data.photos.map((photo, i) => renderPhotoCard(placeId, photo, i + 1)));

  const emptyText = data.count === 0 ? el("p", { class: "empty", text: t("page.photos_empty") }) : null;

  body.replaceChildren(notice, emptyText, gallery, renderAddPhotoForm(placeId, data));
}

async function loadPhotoModal(placeId) {
  try {
    const data = await api(`/api/places/${placeId}/photos`);
    photoModalState.data = data;
    photoModalState.busy = false;
    $("photo-modal-title").textContent = t("page.photos_head", {
      name: data.place_name || t("page.no_name"),
      place_id: placeId
    });
    renderPhotoModalBody();
  } catch (e) {
    photoModalState.busy = false;
    $("photo-modal-close").disabled = false;
    $("photo-modal-body").replaceChildren(
      el("p", { class: "error", text: t("page.photo_load_failed", { reason: e.message }) })
    );
  }
}

async function openPhotoModal(placeId) {
  const modal = $("photo-modal");
  if (!modal) return;
  modal.hidden = false;
  photoModalState = { placeId, data: null, files: [], progress: null, busy: false };
  $("photo-modal-title").textContent = t("page.photos");
  renderPhotoModalBody();
  await loadPhotoModal(placeId);
}

function initPhotoWindow() {
  const modal = el("div", { id: "photo-modal", class: "modal-backdrop", role: "dialog", "aria-modal": "true",
    "aria-labelledby": "photo-modal-title", hidden: true, onclick: (e) => { if (e.target === modal) closePhotoModal(); } },
    el("div", { class: "modal-card" },
      el("div", { class: "modal-head" },
        el("h2", { id: "photo-modal-title" }),
        el("button", { type: "button", id: "photo-modal-close", class: "small", text: t("page.photo_close"),
          onclick: closePhotoModal })),
      el("div", { id: "photo-modal-body", class: "modal-body" })));
  document.body.append(modal);
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && !modal.hidden) closePhotoModal(); });
  window.addEventListener("paste", onWindowPaste);
}
