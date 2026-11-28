"use strict";

const SPOTS = [
  ["filters", () => [$("filters").closest("fieldset")]],
  ["range", () => [$("range-from").closest("fieldset")]],
  ["list", () => [$("clips")]],
  ["problems", () => [part("problems")]],
  ["next_step", () => [part("next_step")]],
  ["flags", () => [part("flags")]],
  ["caption", () => [part("caption")]],
  ["area_description", () => [part("area_description")]],
  ["evidence", () => [part("evidence")]],
  ["transcript", () => [part("transcript")]],
  ["name", () => [$("f-name").closest(".field"), $("f-swaps")]],
  ["alt", () => [$("f-alt").closest(".field")]],
  ["area", () => [$("f-area").closest(".field")]],
  ["maps", () => [$("f-maps").closest(".field"), $("f-maps-search").parentElement]],
  ["same", () => [document.querySelector(".same-box")]],
  ["note", () => [$("f-note").closest(".field")]],
  ["reviewer", () => [$("f-reviewer").closest(".field")]],
  ["buttons", () => [$("verify-hint"), document.querySelector(".actions")]],
];

function part(key) {
  return document.querySelector(`.demo [data-part="${key}"]`);
}

function markSpot(nodes, number, key) {
  if (!nodes.length) return;
  const body = el("div", { class: "spot-body", inert: true });
  const box = el("div", { class: "spot" }, el("span", { class: "spot-tag", "aria-hidden": "true", text: String(number) }), body,
    el("p", { class: "callout" }, el("strong", { text: `${number}.` }), ` ${t(`help.spot.${key}`)}`));
  nodes[0].before(box);
  body.append(...nodes);
}

async function showDemo() {
  const [demo, choices] = await Promise.all([api("help_demo.json"), api("/api/choices")]);
  const open = { clipId: demo.one.clip.clip_id, number: 1 };
  Object.assign(state, { choices, clips: demo.list.clips, open });
  renderList();
  showPlace(demo.one, open);
  $("same-results").replaceChildren(el("ul", { class: "same-list" }, ...demo.same.map(sameCard)));
  SPOTS.forEach(([key, nodes], i) => markSpot(nodes().filter(Boolean), i + 1, key));
}

async function startHelp() {
  try {
    await loadTexts();
    await showDemo();
  } catch (e) {
    showAlert(e.message);
  } finally {
    document.querySelector("main").removeAttribute("aria-busy");
  }
}

startHelp();
