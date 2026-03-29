window.immersivePanel = {
    async activate() { await this.loadJourneys(); await this.loadNoiseTypes(); },
    deactivate() {},

    async loadJourneys() {
        try {
            const d = await api.get('/api/v1/immersive/journeys');
            const el = document.getElementById('imm-journeys');
            el.innerHTML = d.journeys.map(j => `<div class="card protocol-card">
                <div class="flex-between"><h3>${j.title}</h3><span class="badge badge-blue">${j.theme}</span></div>
                <p class="text-sm text-muted">${j.duration_minutes} min &middot; ${j.waypoints.length} waypoints</p>
                <div style="margin-top:var(--space-sm)">${j.waypoints.map(w =>
                    `<span class="badge" style="font-size:0.65rem">${w.name} ${w.frequency || ''}Hz</span>`
                ).join(' ')}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadNoiseTypes() {
        try {
            const d = await api.get('/api/v1/immersive/noise/types');
            const el = document.getElementById('imm-noise-types');
            el.innerHTML = d.types.map(t => `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                <span class="mono">${t.color}</span><span class="text-sm text-muted">${t.description}</span>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async generateNoise() {
        const color = document.getElementById('imm-noise-color').value;
        const amplitude = parseFloat(document.getElementById('imm-noise-amp').value) || 0.3;
        try {
            const d = await api.post('/api/v1/immersive/noise/generate', { color, amplitude, duration_s: 10 });
            document.getElementById('imm-noise-result').innerHTML = `<span class="mono text-sm">RMS: ${d.rms.toFixed(4)} | Peak: ${d.peak.toFixed(4)}</span>`;
            toast(`${color} noise generated`, 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async computeSpatial() {
        const az = parseFloat(document.getElementById('imm-azimuth').value) || 0;
        const el = parseFloat(document.getElementById('imm-elevation').value) || 0;
        const dist = parseFloat(document.getElementById('imm-distance').value) || 1;
        try {
            const d = await api.post('/api/v1/immersive/spatial/compute', { azimuth: az, elevation: el, distance: dist });
            document.getElementById('imm-spatial-result').innerHTML = `
                <div class="grid-2 text-sm">
                    <div>ITD: <span class="mono">${d.itd_us} &mu;s</span></div>
                    <div>ILD: <span class="mono">${d.ild_db} dB</span></div>
                    <div>Gain L: <span class="mono">${d.gain_l}</span></div>
                    <div>Gain R: <span class="mono">${d.gain_r}</span></div>
                </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
