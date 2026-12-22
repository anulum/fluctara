// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Filter the public programme catalogue by session length.
"use strict";

const filter = document.getElementById("duration-filter");
if (filter) {
  const select = filter.querySelector("select");
  const count = filter.querySelector("output");
  const cards = document.querySelectorAll(".offer-card[data-minutes]");
  const update = () => {
    let visible = 0;
    for (const card of cards) {
      const minutes = Number(card.dataset.minutes);
      card.hidden = (select.value === "short" && minutes > 15) ||
        (select.value === "medium" && (minutes <= 15 || minutes > 30)) ||
        (select.value === "long" && minutes <= 30);
      if (!card.hidden) visible++;
    }
    count.textContent = String(visible);
  };
  const restore = () => {
    const length = new URL(location.href).searchParams.get("length");
    select.value = ["short", "medium", "long"].includes(length) ? length : "all";
    update();
  };
  select.addEventListener("change", () => {
    const url = new URL(location.href);
    if (select.value === "all") url.searchParams.delete("length");
    else url.searchParams.set("length", select.value);
    history.replaceState(null, "", url);
    update();
  });
  window.addEventListener("pageshow", restore);
  restore();
  filter.hidden = false;
}
