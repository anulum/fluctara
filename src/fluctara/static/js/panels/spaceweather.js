// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Space Weather Panel: NOAA SWPC measurements, or why there are none

/** Build an element with a class and text content; text is never parsed as HTML. */
function swElement(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
}

/** A metric card with a value, a label and optional detail lines. */
function swCard(value, label, details) {
    const card = swElement('div', 'metric-card');
    card.append(swElement('div', 'stat-value mono', value), swElement('div', 'stat-label', label));
    for (const line of details) card.append(swElement('div', 'text-sm text-muted', line));
    return card;
}

/** Format a UTC epoch in the viewer's locale. */
function swObservedAt(epochSeconds) {
    return `Observed ${new Date(epochSeconds * 1000).toLocaleString()}`;
}

window.spaceweatherPanel = {
    /** Load the current measurement and the alerts evaluated from it. */
    async activate() {
        await Promise.all([this._loadCurrent(), this._loadAlerts()]);
    },
    /** Nothing to release: the panel holds no timers or subscriptions. */
    deactivate() {},

    /** Show the measured Kp and solar wind, or why there is no measurement. */
    async _loadCurrent() {
        const el = document.getElementById('sw-current');
        try {
            const d = await api.get('/api/v1/spaceweather/current');
            el.replaceChildren();
            if (!d.kp || !d.solar_wind) {
                el.append(swElement('p', 'text-muted', `No current measurement. ${d.unavailable_reason || ''}`.trim()));
            } else {
                const grid = swElement('div', 'grid-3');
                grid.append(
                    swCard(d.kp.value.toFixed(2), 'Kp index (estimated)', [
                        d.kp.storm_level ? `NOAA storm level ${d.kp.storm_level}` : 'No geomagnetic storm',
                        swObservedAt(d.kp.timestamp),
                    ]),
                    swCard(`${Math.round(d.solar_wind.speed_km_s)} km/s`, 'Solar wind', [
                        `${d.solar_wind.density_cm3.toFixed(1)} p/cm³ · ${Math.round(d.solar_wind.temperature_k)} K · ${d.solar_wind.spacecraft}`,
                        swObservedAt(d.solar_wind.timestamp),
                    ]),
                    swCard(d.geomagnetic_activity, 'Geomagnetic activity', []),
                );
                el.append(grid);
            }
            const notMeasured = swElement('ul', 'text-sm text-muted');
            for (const [quantity, reason] of Object.entries(d.not_measured || {})) {
                notMeasured.append(swElement('li', '', `${quantity.replaceAll('_', ' ')} — ${reason}`));
            }
            el.append(swElement('p', 'text-sm text-muted', 'Not measured:'), notMeasured);
        } catch (e) {
            el.replaceChildren(swElement('p', 'text-muted', 'Could not load space weather'));
            toast(e.message, 'error');
        }
    },

    /** Show storm and high-speed solar-wind alerts evaluated from the measurement. */
    async _loadAlerts() {
        const el = document.getElementById('sw-alerts');
        try {
            const d = await api.post('/api/v1/spaceweather/alerts/evaluate');
            el.replaceChildren();
            if (!d.alerts.length) {
                el.append(swElement('p', 'text-muted', d.kp === null ? 'No measurement to evaluate' : 'No active alerts'));
                return;
            }
            for (const alert of d.alerts) {
                const card = swElement('div', 'card');
                const header = swElement('div', 'flex-between');
                header.append(swElement('strong', 'text-sm', alert.type.replaceAll('_', ' ')), swElement('span', 'badge', alert.level));
                card.append(header, swElement('div', 'text-sm text-muted', alert.message));
                el.append(card);
            }
        } catch {
            el.replaceChildren(swElement('p', 'text-muted', 'Could not evaluate alerts'));
        }
    },
};
