// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Keyboard access to wide tables in the manual

// The theme wraps the tables as the page loads.
window.addEventListener('load', () => {
    const overflow = new ResizeObserver((entries) => {
        for (const { target } of entries) {
            if (target.scrollWidth > target.clientWidth) {
                target.tabIndex = 0;
            } else {
                target.removeAttribute('tabindex');
            }
        }
    });
    for (const wrapper of document.querySelectorAll('article .md-typeset__scrollwrap')) {
        wrapper.setAttribute('role', 'group');
        wrapper.setAttribute('aria-label', wrapper.querySelector('caption')?.textContent.trim() || 'Data table');
        overflow.observe(wrapper);
    }
});
