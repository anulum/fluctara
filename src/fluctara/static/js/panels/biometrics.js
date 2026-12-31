// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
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
                el.innerHTML = `<span class="text-muted">Need more samples (have ${d.buffer_len})</span>`;
                return;
            }
            el.innerHTML = `
                <div class="grid-3">
                    <div class="metric-card"><div class="stat-value">${d.rmssd?.toFixed(1) ?? '--'}</div><div class="stat-label">RMSSD</div></div>
                    <div class="metric-card"><div class="stat-value">${d.sdnn?.toFixed(1) ?? '--'}</div><div class="stat-label">SDNN</div></div>
                    <div class="metric-card"><div class="stat-value">${d.mean_rr?.toFixed(0) ?? '--'}</div><div class="stat-label">Mean RR</div></div>
                </div>
            `;
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Show the band powers for a short synthetic sample. */
    async analyseBands() {
        const n = 256;
        const signal = Array.from({ length: n }, () => (Math.random() - 0.5) * 100);
        try {
            const d = await api.post('/api/v1/biometrics/eeg/band_powers', { signal });
            this._renderBands(d);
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

    _renderBands(bp) {
        const container = document.getElementById('bio-bands');
        if (!container) return;
        const bands = ['delta', 'theta', 'alpha', 'beta', 'gamma'];
        const colors = { delta: 'var(--band-delta)', theta: 'var(--band-theta)', alpha: 'var(--band-alpha)', beta: 'var(--band-beta)', gamma: 'var(--band-gamma)' };
        const maxPower = Math.max(...bands.map(b => bp[b] ?? 0), 0.01);
        container.innerHTML = bands.map(b => {
            const val = bp[b] ?? 0;
            const pct = (val / maxPower * 100).toFixed(1);
            return `<div class="band-bar-row">
                <span class="band-bar-label">${b}</span>
                <div class="band-bar-track"><div class="band-bar-fill" style="width:${pct}%;background:${colors[b]}"></div></div>
                <span class="band-bar-value">${val.toFixed(2)}</span>
            </div>`;
        }).join('');
    },

    async refresh() {
        try {
            const state = await api.get('/api/v1/biometrics/loop/state');
            document.getElementById('bio-loop-state').textContent = state.state ?? '--';
        } catch {}
    }
};
