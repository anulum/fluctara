// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Controls for lists returned by the dashboard API

/**
 * Build panel content from DOM nodes and text, including names supplied by users.
 * @param {string} tag HTML element name chosen by the renderer.
 * @param {string} classes CSS classes for the element.
 * @param {...(Node|string)} children Text or already constructed DOM nodes.
 * @returns {HTMLElement} The detached element.
 */
function panelNode(tag, classes, ...children) {
    const node = document.createElement(tag);
    node.className = classes;
    node.append(...children);
    return node;
}

/**
 * Keep the action and its record together when a list is refreshed or reordered.
 * @param {string} classes Button presentation.
 * @param {() => void} run The operation for this particular record.
 * @param {...(Node|string)} children Visible content, also used for the accessible name.
 * @returns {HTMLButtonElement} A native button that cannot submit a surrounding form.
 */
function panelButton(classes, run, ...children) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = classes;
    button.append(...children);
    listenPanelButton(button, run);
    return button;
}

/**
 * Place session controls in a native table with their column headers.
 * @param {string[]} headings Ordered names for display and assistive technology.
 * @param {HTMLTableRowElement[]} rows Data rows with their own actions.
 * @returns {HTMLElement} Complete table ready for insertion.
 */
function panelTable(headings, rows) {
    const labels = headings.map(label => panelNode('th', '', label));
    return panelNode('table', '',
        panelNode('thead', '', panelNode('tr', '', ...labels)),
        panelNode('tbody', '', ...rows));
}


/**
 * Replace a complete list with its records or a message in the same container.
 * @param {HTMLElement} list Container for this visit.
 * @param {HTMLElement[]} records Rendered records with their own listeners.
 * @param {string} empty What the user sees when the catalogue has no entries.
 */
function replacePanelList(list, records, empty) {
    if (records.length) list.replaceChildren(...records);
    else list.replaceChildren(panelNode('p', 'text-muted', empty));
}
