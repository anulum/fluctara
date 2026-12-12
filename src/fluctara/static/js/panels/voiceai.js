window.voiceaiPanel = {
    async activate() { await this.loadSoundscapeTypes(); },
    deactivate() { this.clearTwin(); },
    twinRequest: 0,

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

    /** Discard the previous account's levels and invalidate any outstanding response. */
    clearTwin(message = '') {
        this.twinRequest++;
        for (const field of ['stress', 'energy', 'focus']) {
            const slider = document.getElementById('vai-twin-' + field);
            slider.value = slider.defaultValue;
        }
        document.getElementById('vai-twin-result').textContent = message;
    },

    /** Submit personal levels only after a value-free permission check. */
    async updateTwin() { await this.syncTwin(true); },

    /** Read the signed-in account's twin without sending input values. */
    async loadTwin() { await this.syncTwin(false); },

    /** Keep the server authoritative and discard late replies after a panel change. */
    async syncTwin(write) {
        const request = ++this.twinRequest;
        const result = document.getElementById('vai-twin-result');
        result.textContent = '';
        const choice = 'Biometric consent is required to use your digital twin.';
        try {
            const decision = await api.post('/api/v1/privacy/processing/check', {
                purpose: 'PUR-BIOMETRIC', action: write ? 'collect' : 'use'
            });
            if (request !== this.twinRequest) return;
            if (decision?.allowed !== true) return this.clearTwin(choice);
            const path = '/api/v1/voiceai/twin';
            const fields = ['stress', 'energy', 'focus'];
            const data = write
                ? await api.post(path, Object.fromEntries(fields.map(field =>
                    [field, document.getElementById('vai-twin-' + field).valueAsNumber])))
                : await api.get(path);
            if (request !== this.twinRequest) return;
            if (!data) return this.clearTwin('No saved digital twin.');
            for (const field of fields) {
                document.getElementById('vai-twin-' + field).value = data[field + '_level'];
            }
            const values = [data.stress_level, data.energy_level, data.focus_level, data.sleep_quality];
            const labels = ['Stress', 'Energy', 'Focus', 'Sleep'];
            result.textContent = values.map((value, i) =>
                labels[i] + ': ' + Math.round(value * 100) + '%').join(' · ')
                + ' · Recommended: ' + data.recommended_protocol;
        } catch (error) {
            if (request !== this.twinRequest) return;
            this.clearTwin(error.message.startsWith('403:') ? choice : 'Unable to access your digital twin.');
        }
    }
};

window.addEventListener('auth-expired', () => window.voiceaiPanel.clearTwin());
window.addEventListener('storage', event => {
    if (event.key === 'fluctara_token' || event.key === null) window.voiceaiPanel.clearTwin();
});
document.addEventListener('visibilitychange', () => {
    if (document.hidden) window.voiceaiPanel.clearTwin();
});

document.getElementById('vai-twin-update').addEventListener('click', () => window.voiceaiPanel.updateTwin());
document.getElementById('vai-twin-load').addEventListener('click', () => window.voiceaiPanel.loadTwin());

// The privacy controls announce withdrawals to other tabs on the same origin.
if (typeof BroadcastChannel !== 'undefined') {
    const withdrawals = new BroadcastChannel('fluctara:privacy-withdrawal');
    withdrawals.onmessage = event => {
        if (event.data === 'PUR-BIOMETRIC') window.voiceaiPanel.clearTwin('Biometric consent withdrawn.');
    };
}
