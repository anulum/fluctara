// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Transient dashboard feedback

/**
 * Announce the result without capturing clicks or moving keyboard focus.
 * @param {string} message Short user-facing outcome.
 * @param {string} type Informational, successful, warning or error state.
 * @param {number} duration Milliseconds to keep this item visible.
 */
window.toast = function(message, type = 'info', duration = 3000) {
    const item = document.createElement('div');
    item.dataset.tone = type;
    item.textContent = message;
    document.getElementById('panel-notices').append(item);
    setTimeout(() => item.remove(), duration);
};
