// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Keyboard access to generated reference markup

document.addEventListener('DOMContentLoaded', () => {
    for (const caption of document.querySelectorAll('.caption[role="heading"]:not([aria-level])')) {
        caption.setAttribute('aria-level', caption.closest('.sphinxsidebarwrapper') ? '4' : '2');
    }

    const overflow = new ResizeObserver((entries) => {
        for (const { target } of entries) {
            if (target.scrollWidth > target.clientWidth || target.scrollHeight > target.clientHeight) {
                target.setAttribute('tabindex', '0');
            } else {
                target.removeAttribute('tabindex');
            }
        }
    });
    for (const block of document.querySelectorAll('div.highlight pre')) {
        overflow.observe(block);
    }
});
