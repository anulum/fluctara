// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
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

/** Render a status as text. The caller chooses a colour from the panel palette. */
function panelBadge(text, colour = '') {
    return panelNode('span', colour ? 'badge badge-' + colour : 'badge', text);
}

/** Pair the record title with its status in the card's first row. */
function panelHeading(title, status) {
    return panelNode('div', 'flex-between', panelNode('h4', '', title), status);
}

/** Show the label above the value in a compact summary. */
function panelSummary(label, value) {
    return panelNode('div', '', panelNode('span', 'text-sm text-muted', label),
        panelNode('div', 'mono', value));
}

/** Show the value above the label in a measurement grid. */
function panelMetric(label, value) {
    return panelNode('div', 'metric-card', panelNode('div', 'stat-value', value),
        panelNode('div', 'stat-label', label));
}

/** Keep decorative widths within the track. The label carries the actual value. */
function panelProgress(percent, colour) {
    const fill = panelNode('div', 'fill');
    fill.style.width = Math.min(100, Math.max(0, Number(percent) || 0)) + '%';
    if (colour) fill.style.background = colour;
    return panelNode('div', 'progress-bar', fill);
}

/** Use the same scale, order and units for a live frame and a single EEG sample. */
function renderPanelBands(container, powers) {
    if (!container) return;
    const bands = ['delta', 'theta', 'alpha', 'beta', 'gamma'];
    const max = Math.max(...bands.map(band => powers[band] ?? 0), 0.01);
    container.replaceChildren(...bands.map(band => {
        const value = powers[band] ?? 0;
        const bar = panelNode('div', 'band-bar-fill');
        bar.style.width = Math.max(0, value / max * 100).toFixed(1) + '%';
        bar.style.background = 'var(--band-' + band + ')';
        return panelNode('div', 'band-bar-row',
            panelNode('span', 'band-bar-label', band),
            panelNode('div', 'band-bar-track', bar),
            panelNode('span', 'band-bar-value', value.toFixed(2)));
    }));
}

/** Construct a gauge or phase marker with the renderer's own SVG attributes. */
function panelSvg(tag, attributes, ...children) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.append(...children);
    return node;
}
