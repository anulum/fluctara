// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio journeys, noise levels and spatial parameters

window.immersivePanel = {
    async activate() { await this.loadJourneys(); await this.loadNoiseTypes(); },
    deactivate() {},

    async loadJourneys() {
        try {
            const d = await api.get('/api/v1/immersive/journeys');
            const el = document.getElementById('imm-journeys');
            el.replaceChildren(...d.journeys.map(j => panelNode('div', 'card protocol-card',
                panelNode('div', 'flex-between', panelNode('h3', '', j.title), panelBadge(j.theme, 'blue')),
                panelNode('p', 'text-sm text-muted', j.duration_minutes, ' min · ', j.waypoints.length, ' waypoints'),
                panelNode('div', 'status-list spaced', ...j.waypoints.map(w =>
                    panelBadge(w.frequency == null ? w.name : `${w.name} ${w.frequency}Hz`))))));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadNoiseTypes() {
        try {
            const d = await api.get('/api/v1/immersive/noise/types');
            const el = document.getElementById('imm-noise-types');
            el.replaceChildren(...d.types.map(t => panelNode('div', 'flex-between list-entry',
                panelNode('span', 'mono', t.color), panelNode('span', 'text-sm text-muted', t.description))));
        } catch (e) { toast(e.message, 'error'); }
    },

    async generateNoise() {
        const color = document.getElementById('imm-noise-color').value;
        const amplitude = parseFloat(document.getElementById('imm-noise-amp').value) || 0.3;
        try {
            const d = await api.post('/api/v1/immersive/noise/generate', { color, amplitude, duration_s: 10 });
            document.getElementById('imm-noise-result').replaceChildren(
                panelNode('span', 'mono text-sm', `RMS: ${d.rms.toFixed(4)} | Peak: ${d.peak.toFixed(4)}`));
            toast(`${color} noise generated`, 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async computeSpatial() {
        const az = parseFloat(document.getElementById('imm-azimuth').value) || 0;
        const el = parseFloat(document.getElementById('imm-elevation').value) || 0;
        const dist = parseFloat(document.getElementById('imm-distance').value) || 1;
        try {
            const d = await api.post('/api/v1/immersive/spatial/compute', { azimuth: az, elevation: el, distance: dist });
            const field = (label, value) => panelNode('div', '', label, ': ', panelNode('span', 'mono', value));
            document.getElementById('imm-spatial-result').replaceChildren(panelNode('div', 'grid-2 text-sm',
                field('ITD', d.itd_us + ' μs'), field('ILD', d.ild_db + ' dB'),
                field('Gain L', d.gain_l), field('Gain R', d.gain_r)));
        } catch (e) { toast(e.message, 'error'); }
    }
};
