"use strict";

const TEXTS = {};
const STORE = { name: "tvna.reviewer", range: "tvna.range", filter: "tvna.filter", done: "tvna.show_done" };
// The pipeline's steps, in order; href null = that page is not built yet.
const STEPS = [
  { key: "clean", href: "/" },
  { key: "match", href: "match.html" },
  { key: "photos", href: null },
  { key: "publish", href: null },
];

const $ = (id) => document.getElementById(id);

function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "text") node.textContent = value;
    else if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...kids.filter((kid) => kid !== null && kid !== undefined && kid !== false));
  return node;
}

function remember(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private window: not remembered */ }
}

function recall(key, fallback) {
  try {
    const value = JSON.parse(localStorage.getItem(key));
    return value === null ? fallback : value;
  } catch {
    return fallback;
  }
}

function textOrNull(value) {
  const text = typeof value === "string" ? value.trim() : "";
  return text === "" ? null : text;
}

function stepLabel(index) {
  return t("steps.item", { number: index + 1, name: t(`steps.${STEPS[index].key}`) });
}

function renderSteps(current) {
  const nav = $("steps");
  nav.setAttribute("aria-label", t("steps.label"));
  nav.replaceChildren(el("ol", {}, ...STEPS.map((step, i) => {
    const here = step.key === current;
    return el("li", { class: here ? "here" : null },
      step.href && !here ? el("a", { href: step.href, text: stepLabel(i) })
        : el("span", { "aria-current": here ? "step" : null, "aria-disabled": step.href ? null : "true", text: stepLabel(i) }));
  })));
}

function nextStepLink(current) {
  const at = STEPS.findIndex((step) => step.key === current) + 1;
  if (at < 1 || at >= STEPS.length || !STEPS[at].href) return null;
  return el("a", { class: "button-link primary", href: STEPS[at].href, text: t("steps.next", { step: stepLabel(at) }) });
}

function fillRangeInputs() {
  const range = recall(STORE.range, {});
  $("range-from").value = Number.isInteger(range.from) ? range.from : "";
  $("range-to").value = Number.isInteger(range.to) ? range.to : "";
}

function readRangeInputs() {
  const value = (id) => {
    const n = Number.parseInt($(id).value, 10);
    return Number.isFinite(n) && n > 0 ? n : null;
  };
  const range = { from: value("range-from"), to: value("range-to") };
  remember(STORE.range, range);
  return range;
}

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
