// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Visitor-initiated sharing of public canonical links.
"use strict";

document.querySelectorAll("[data-share-url]").forEach((group) => {
  const url = group.dataset.shareUrl;
  const native = group.querySelector("[data-share-native]");
  const copy = group.querySelector("[data-share-copy]");
  const input = group.querySelector("input");
  const status = group.querySelector('[role="status"]');
  let pending = false;

  function manualCopy() {
    input.hidden = false;
    input.focus();
    input.select();
    status.textContent = "Скопируйте выбранную ссылку или выберите «Отправить ссылку по электронной почте».";
  }

  copy.hidden = false;
  copy.addEventListener("click", async () => {
    if (pending) return;
    pending = true;
    copy.disabled = true;
    try {
      if (!navigator.clipboard) {
        manualCopy();
        return;
      }
      await navigator.clipboard.writeText(url);
      input.hidden = true;
      status.textContent = "Ссылка скопирована.";
    } catch {
      manualCopy();
    } finally {
      pending = false;
      copy.disabled = false;
    }
  });

  if (typeof navigator.share === "function") {
    native.hidden = false;
    native.addEventListener("click", async () => {
      if (pending) return;
      pending = true;
      native.disabled = true;
      status.textContent = "";
      try {
        await navigator.share({ title: document.title, url });
      } catch (error) {
        if (error.name !== "AbortError") manualCopy();
      } finally {
        pending = false;
        native.disabled = false;
      }
    });
  }
});
