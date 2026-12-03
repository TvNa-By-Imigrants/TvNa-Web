"use strict";

// --- Photo modal (stage 5d) ---

const IMAGE_FILE = /\.(heic|heif|jpe?g|png|webp)$/i;

function blankPhotoForm() {
  return { url: "", credit: "", source: "Google Maps", other: "", fileDataUrl: null };
}

function emptyPhotoState() {
  return { placeId: null, data: null, busy: false, ...blankPhotoForm() };
}

// The form is rendered from this state, so re-rendering never wipes what someone typed.
let photoModalState = emptyPhotoState();

function stillOpen(placeId) {
  return photoModalState.placeId === placeId;
}

function closePhotoModal() {
  const modal = $("photo-modal");
  if (!modal) return;
  modal.hidden = true;
  photoModalState = emptyPhotoState();
}

async function removePhoto(placeId, number) {
  if (photoModalState.busy) return;
  if (!confirm(t("page.photo_remove_confirm", { number }))) return;
  photoModalState.busy = true;
  renderPhotoModalBody();
  try {
    await api(`/api/places/${placeId}/photos/${number}/remove`, {});
    if (!stillOpen(placeId)) return;
    await loadPhotoModal(placeId);
  } catch (e) {
    if (!stillOpen(placeId)) return;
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
    if (!stillOpen(placeId)) return;
    await loadPhotoModal(placeId);
  } catch (e) {
    if (!stillOpen(placeId)) return;
    photoModalState.busy = false;
    alert(t("page.photo_move_failed", { reason: e.message }));
    renderPhotoModalBody();
  }
}

function isImageFile(file) {
  if (!file) return false;
  // Desktop browsers often leave file.type empty for .heic, so check the name too.
  return (file.type || "").toLowerCase().startsWith("image/") || IMAGE_FILE.test(file.name || "");
}

function handleImageFile(file) {
  const placeId = photoModalState.placeId;
  if (!placeId || !isImageFile(file)) return;
  const reader = new FileReader();
  reader.onload = (e) => {
    if (!stillOpen(placeId)) return;
    photoModalState.fileDataUrl = e.target.result;
    refreshPhotoMedia();
  };
  reader.readAsDataURL(file);
}

function onWindowPaste(e) {
  const modal = $("photo-modal");
  if (!modal || modal.hidden) return;
  if (e.clipboardData && e.clipboardData.items) {
    for (const item of e.clipboardData.items) {
      if (isImageFile(item)) {
        const file = item.getAsFile();
        if (file) {
          e.preventDefault();
          handleImageFile(file);
          return;
        }
      }
    }
  }
}

async function uploadPhoto(placeId) {
  if (photoModalState.busy) return;
  const credit = textOrNull(photoModalState.credit);
  if (!credit) {
    alert(t("page.photo_credit_needed"));
    if ($("p-credit")) $("p-credit").focus();
    return;
  }
  let source = photoModalState.source;
  if (source === "Other:") {
    const other = textOrNull(photoModalState.other);
    source = other ? `Other: ${other}` : "Other: Unspecified";
  }
  const url = textOrNull(photoModalState.url);
  const data = photoModalState.fileDataUrl;
  if (!data && !url) {
    alert(t("page.photo_image_needed"));
    return;
  }

  photoModalState.busy = true;
  renderPhotoModalBody();
  const payload = { source, credit };
  if (data) payload.data = data;
  else payload.url = url;

  try {
    await api(`/api/places/${placeId}/photos`, payload);
    if (!stillOpen(placeId)) return;
    Object.assign(photoModalState, blankPhotoForm());
    await loadPhotoModal(placeId);
  } catch (e) {
    if (!stillOpen(placeId)) return;
    photoModalState.busy = false;
    alert(e.message);
    renderPhotoModalBody();
  }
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

function photoDropzone() {
  const fileInput = el("input", {
    type: "file", id: "p-file", accept: "image/jpeg,image/png,image/webp,image/heic", hidden: true,
    onchange: (e) => { if (e.target.files && e.target.files[0]) handleImageFile(e.target.files[0]); }
  });
  return el("div", {
    class: "photo-dropzone",
    onclick: () => fileInput.click(),
    ondragover: (e) => { e.preventDefault(); e.currentTarget.classList.add("dragover"); },
    ondragleave: (e) => e.currentTarget.classList.remove("dragover"),
    ondrop: (e) => {
      e.preventDefault();
      e.currentTarget.classList.remove("dragover");
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        handleImageFile(e.dataTransfer.files[0]);
      }
    }
  }, el("p", { class: "hint", text: t("page.photo_drop_hint") }), fileInput);
}

function photoPreview() {
  return el("div", { class: "photo-preview-wrap" },
    el("img", { class: "photo-preview-img", src: photoModalState.fileDataUrl, alt: t("page.photo_preview") }),
    el("button", { type: "button", class: "small", text: t("page.photo_clear"),
      onclick: () => { photoModalState.fileDataUrl = null; refreshPhotoMedia(); } }));
}

function refreshPhotoMedia() {
  const box = $("p-media");
  if (box) box.replaceChildren(photoModalState.fileDataUrl ? photoPreview() : photoDropzone());
}

function refreshPhotoSource() {
  const select = $("p-source");
  const box = $("p-source-extra");
  if (!select || !box) return;
  photoModalState.source = select.value;
  box.replaceChildren(otherField());
}

function otherField() {
  return photoModalState.source === "Other:" ? el("input", {
    type: "text", id: "p-source-other", placeholder: t("page.photo_source_other_placeholder"),
    value: photoModalState.other, oninput: (e) => { photoModalState.other = e.target.value; }
  }) : null;
}

function renderAddPhotoForm(placeId, data) {
  if (data.count >= data.max) {
    return el("p", { class: "hint", text: t("page.photo_full") });
  }

  const urlInput = el("input", {
    type: "url", id: "p-url", placeholder: t("page.photo_url_placeholder"), autocomplete: "off",
    value: photoModalState.url,
    oninput: (e) => {
      photoModalState.url = e.target.value;
      if (photoModalState.url && photoModalState.fileDataUrl) {
        photoModalState.fileDataUrl = null;
        refreshPhotoMedia();
      }
    }
  });

  const sourceSelect = el("select", { id: "p-source", onchange: refreshPhotoSource },
    el("option", { value: "Google Maps", text: "Google Maps" }),
    el("option", { value: "Shop's own page", text: "Shop's own page" }),
    el("option", { value: "Own photo", text: "Own photo" }),
    el("option", { value: "Other:", text: "Other:" }));
  sourceSelect.value = photoModalState.source;

  const creditInput = el("input", {
    type: "text", id: "p-credit", placeholder: t("page.photo_credit_placeholder"), required: true,
    value: photoModalState.credit, oninput: (e) => { photoModalState.credit = e.target.value; }
  });

  const uploadBtn = el("button", {
    type: "button", class: "primary", id: "p-upload", disabled: photoModalState.busy,
    text: photoModalState.busy ? t("page.photo_uploading") : t("page.photo_upload"),
    onclick: () => uploadPhoto(placeId)
  });

  return el("div", { class: "photo-add-box" },
    el("h3", { text: t("page.photo_add_head") }),
    el("div", { id: "p-media" }, photoModalState.fileDataUrl ? photoPreview() : photoDropzone()),
    el("div", { class: "field" },
      el("label", { for: "p-url", text: t("page.photo_or_url") }),
      urlInput),
    el("div", { class: "pair" },
      el("div", { class: "field" },
        el("label", { for: "p-source", text: t("page.photo_source") }),
        sourceSelect,
        el("div", { id: "p-source-extra" }, otherField())),
      el("div", { class: "field" },
        el("label", { for: "p-credit", text: t("page.photo_credit") }),
        creditInput)),
    el("div", { class: "row" }, uploadBtn));
}

function renderPhotoModalBody() {
  const body = $("photo-modal-body");
  if (!body) return;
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
    if (!stillOpen(placeId)) return;  // closed, or another place's modal was opened meanwhile
    photoModalState.data = data;
    photoModalState.busy = false;
    $("photo-modal-title").textContent = t("page.photos_head", {
      name: data.place_name || t("page.no_name"),
      place_id: placeId
    });
    renderPhotoModalBody();
  } catch (e) {
    if (!stillOpen(placeId)) return;
    $("photo-modal-body").replaceChildren(
      el("p", { class: "error", text: t("page.photo_load_failed", { reason: e.message }) })
    );
  }
}

async function openPhotoModal(placeId) {
  const modal = $("photo-modal");
  if (!modal) return;
  modal.hidden = false;
  photoModalState = { ...emptyPhotoState(), placeId };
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
        el("button", { type: "button", class: "small", text: t("page.photo_close"), onclick: closePhotoModal })),
      el("div", { id: "photo-modal-body", class: "modal-body" })));
  document.body.append(modal);
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && !modal.hidden) closePhotoModal(); });
  window.addEventListener("paste", onWindowPaste);
}
