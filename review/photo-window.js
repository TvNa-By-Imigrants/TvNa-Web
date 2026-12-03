"use strict";

// --- Photo modal (stage 5d) ---

let photoModalState = {
  placeId: null,
  data: null,
  fileDataUrl: null,
  busy: false,
};

function closePhotoModal() {
  const modal = $("photo-modal");
  if (!modal) return;
  modal.hidden = true;
  const placeId = photoModalState.placeId;
  photoModalState = { placeId: null, data: null, fileDataUrl: null, busy: false };
  // Let the page it opened from refresh (the place may now have enough photos to move on).
  if (typeof onPhotosChanged === "function") onPhotosChanged(placeId);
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

function handleImageFile(file) {
  if (!file || !file.type.startsWith("image/")) return;
  const reader = new FileReader();
  reader.onload = (e) => {
    photoModalState.fileDataUrl = e.target.result;
    renderPhotoModalBody();
  };
  reader.readAsDataURL(file);
}

function onWindowPaste(e) {
  const modal = $("photo-modal");
  if (!modal || modal.hidden) return;
  if (e.clipboardData && e.clipboardData.items) {
    for (const item of e.clipboardData.items) {
      if (item.type.startsWith("image/")) {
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
  const dataVal = photoModalState.fileDataUrl;
  if (!dataVal && !urlVal) {
    alert(t("page.photo_image_needed"));
    return;
  }

  photoModalState.busy = true;
  renderPhotoModalBody();
  const payload = { source, credit };
  if (dataVal) payload.data = dataVal;
  else payload.url = urlVal;

  try {
    await api(`/api/places/${placeId}/photos`, payload);
    photoModalState.fileDataUrl = null;
    await loadPhotoModal(placeId);
  } catch (e) {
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

function renderAddPhotoForm(placeId, data) {
  if (data.count >= data.max) {
    return el("p", { class: "hint", text: t("page.photo_full") });
  }

  const fileInput = el("input", {
    type: "file", id: "p-file", accept: "image/jpeg,image/png,image/webp,image/heic", hidden: true,
    onchange: (e) => { if (e.target.files && e.target.files[0]) handleImageFile(e.target.files[0]); }
  });

  const dropzone = el("div", {
    class: "photo-dropzone",
    onclick: () => fileInput.click(),
    ondragover: (e) => { e.preventDefault(); dropzone.classList.add("dragover"); },
    ondragleave: () => dropzone.classList.remove("dragover"),
    ondrop: (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        handleImageFile(e.dataTransfer.files[0]);
      }
    }
  }, el("p", { class: "hint", text: t("page.photo_drop_hint") }), fileInput);

  let previewBox = null;
  if (photoModalState.fileDataUrl) {
    previewBox = el("div", { class: "photo-preview-wrap" },
      el("img", { class: "photo-preview-img", src: photoModalState.fileDataUrl, alt: t("page.photo_preview") }),
      el("button", { type: "button", class: "small", text: t("page.photo_clear"),
        onclick: () => { photoModalState.fileDataUrl = null; renderPhotoModalBody(); } }));
  }

  const urlInput = el("input", {
    type: "url", id: "p-url", placeholder: t("page.photo_url_placeholder"), autocomplete: "off",
    oninput: () => {
      if (urlInput.value && photoModalState.fileDataUrl) {
        photoModalState.fileDataUrl = null;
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
    text: photoModalState.busy ? t("page.photo_uploading") : t("page.photo_upload"),
    onclick: () => uploadPhoto(placeId)
  });

  return el("div", { class: "photo-add-box" },
    el("h3", { text: t("page.photo_add_head") }),
    previewBox || dropzone,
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
    $("photo-modal-body").replaceChildren(
      el("p", { class: "error", text: t("page.photo_load_failed", { reason: e.message }) })
    );
  }
}

async function openPhotoModal(placeId) {
  const modal = $("photo-modal");
  if (!modal) return;
  modal.hidden = false;
  photoModalState = { placeId, data: null, fileDataUrl: null, busy: false };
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
