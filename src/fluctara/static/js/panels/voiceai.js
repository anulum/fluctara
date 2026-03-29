window.voiceaiPanel = {
    async activate() { await this.loadSoundscapeTypes(); },
    deactivate() {},

    async analyzeVoice() {
        const uid = document.getElementById('vai-user-id').value || 'default';
        try {
            const d = await api.post('/api/v1/voiceai/voice/analyze', { user_id: uid });
            const el = document.getElementById('vai-biomarkers');
            el.innerHTML = `<div class="grid-3">
                <div class="metric-card"><div class="stat-value">${d.pitch_mean_hz.toFixed(0)}</div><div class="stat-label">Pitch Hz</div></div>
                <div class="metric-card"><div class="stat-value">${d.hnr_db.toFixed(1)}</div><div class="stat-label">HNR dB</div></div>
                <div class="metric-card"><div class="stat-value">${d.speaking_rate_sps.toFixed(1)}</div><div class="stat-label">Speech Rate</div></div>
                <div class="metric-card"><div class="stat-value">${(d.stress_indicator * 100).toFixed(0)}%</div><div class="stat-label">Stress</div></div>
                <div class="metric-card"><div class="stat-value">${(d.fatigue_indicator * 100).toFixed(0)}%</div><div class="stat-label">Fatigue</div></div>
                <div class="metric-card"><div class="stat-value">${d.mood_estimate}</div><div class="stat-label">Mood</div></div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadSoundscapeTypes() {
        try {
            const d = await api.get('/api/v1/voiceai/soundscape/types');
            const el = document.getElementById('vai-soundscape-types');
            const sel = document.getElementById('vai-soundscape-sel');
            el.innerHTML = d.types.map(t => `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                <span class="mono">${t.type}</span><span class="text-sm text-muted">${t.description}</span>
            </div>`).join('');
            sel.innerHTML = d.types.map(t => `<option value="${t.type}">${t.type}</option>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async generateSoundscape() {
        const type = document.getElementById('vai-soundscape-sel').value;
        const intensity = parseFloat(document.getElementById('vai-intensity').value) || 0.5;
        try {
            const d = await api.post('/api/v1/voiceai/soundscape/generate', { soundscape_type: type, intensity });
            document.getElementById('vai-soundscape-result').innerHTML =
                `<span class="mono text-sm">Type: ${d.soundscape_type} | RMS: ${d.rms.toFixed(4)} | ${d.duration_minutes}min</span>`;
            toast('Soundscape generated', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async updateTwin() {
        const uid = document.getElementById('vai-user-id').value || 'default';
        const stress = parseFloat(document.getElementById('vai-twin-stress').value);
        const energy = parseFloat(document.getElementById('vai-twin-energy').value);
        const focus = parseFloat(document.getElementById('vai-twin-focus').value);
        try {
            const d = await api.post(`/api/v1/voiceai/twin/${uid}`, { stress, energy, focus });
            document.getElementById('vai-twin-result').innerHTML = `
                <div class="grid-2 text-sm">
                    <div>Stress: <span class="mono">${(d.stress_level * 100).toFixed(0)}%</span></div>
                    <div>Energy: <span class="mono">${(d.energy_level * 100).toFixed(0)}%</span></div>
                    <div>Focus: <span class="mono">${(d.focus_level * 100).toFixed(0)}%</span></div>
                    <div>Sleep: <span class="mono">${(d.sleep_quality * 100).toFixed(0)}%</span></div>
                </div>
                <div style="margin-top:4px">Recommended: <span class="badge badge-blue">${d.recommended_protocol}</span></div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTwin() {
        const uid = document.getElementById('vai-user-id').value || 'default';
        try {
            const d = await api.get(`/api/v1/voiceai/twin/${uid}`);
            document.getElementById('vai-twin-stress').value = d.stress_level;
            document.getElementById('vai-twin-energy').value = d.energy_level;
            document.getElementById('vai-twin-focus').value = d.focus_level;
        } catch { /* no twin yet */ }
    }
};
