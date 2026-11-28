"use strict";

const TEXTS = {};

const $ = (id) => document.getElementById(id);

function t(key, values = {}) {
  const text = TEXTS[key];
  if (typeof text !== "string") return key;
  return text.replace(/\{\{|\}\}|\{(\w+)\}/g, (m, name) => {
    if (m === "{{") return "{";
    if (m === "}}") return "}";
    return name in values ? String(values[name]) : m;
  });
}

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function api(path, body) {
  const options = body === undefined ? {}
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let answer;
  try {
    answer = await fetch(path, options);
  } catch {
    throw new ApiError(0, t("page.offline"));
  }
  let data = null;
  try { data = await answer.json(); } catch { /* not JSON: the message below */ }
  if (!answer.ok) throw new ApiError(answer.status, data && data.error ? data.error : t("page.http_error", { code: answer.status }));
  return data;
}

function showAlert(message) {
  const box = $("alert");
  box.textContent = message || "";
  box.hidden = !message;
}

async function loadTexts() {
  Object.assign(TEXTS, await api("/api/texts"));
  for (const node of document.querySelectorAll("[data-text]")) node.textContent = t(node.dataset.text);
}
