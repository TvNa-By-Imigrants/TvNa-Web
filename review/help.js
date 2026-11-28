"use strict";

loadTexts()
  .catch((e) => showAlert(e.message))
  .finally(() => document.querySelector("main").removeAttribute("aria-busy"));
