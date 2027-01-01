// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Heart rate intervals and simulated EEG controls

window.biometricsPanel = {
    activate() { this.refresh(); },
    deactivate() {},

    async addRR() {
        const rr = parseFloat(document.getElementById('bio-rr-input').value);
        if (isNaN(rr)) return;
        try {
            await api.post('/api/v1/biometrics/hrv/add', { rr_ms: rr });
            toast(`RR ${rr}ms added`, 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Request variability for the account’s existing interval buffer. */
    async analyseHRV() {
        try {
            const d = await api.get('/api/v1/biometrics/hrv/analyze');
            const el = document.getElementById('bio-hrv-results');
            if (d.status === 'insufficient_data') {
                el.replaceChildren(panelNode('span', 'text-muted', `Need more samples (have ${d.buffer_len})`));
                return;
            }
            el.replaceChildren(panelNode('div', 'grid-3',
                panelMetric('RMSSD', d.rmssd?.toFixed(1) ?? '--'),
                panelMetric('SDNN', d.sdnn?.toFixed(1) ?? '--'),
                panelMetric('Mean RR', d.mean_rr?.toFixed(0) ?? '--')));
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Show the band powers for a short synthetic sample. */
    async analyseBands() {
        const n = 256;
        const signal = Array.from({ length: n }, () => (Math.random() - 0.5) * 100);
        try {
            const d = await api.post('/api/v1/biometrics/eeg/band_powers', { signal });
            renderPanelBands(document.getElementById('bio-bands'), d);
        } catch (e) { toast(e.message, 'error'); }
    },

    async peakFrequency() {
        const n = 256;
        const hz = 10;
        const signal = Array.from({ length: n }, (_, i) => Math.sin(2 * Math.PI * hz * i / 256) * 50 + (Math.random() - 0.5) * 10);
        try {
            const d = await api.post('/api/v1/biometrics/eeg/peak_frequency', { signal });
            document.getElementById('bio-peak-hz').textContent = `${d.peak_hz?.toFixed(2) ?? '--'} Hz`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async refresh() {
        try {
            const state = await api.get('/api/v1/biometrics/loop/state');
            document.getElementById('bio-loop-state').textContent = state.state ?? '--';
        } catch {}
    }
};
