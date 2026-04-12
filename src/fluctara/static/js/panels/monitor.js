// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Biometric Monitor Panel (Phase 6)
window.monitorPanel = {
    _sessionId: null,
    _interval: null,

    async activate() {
        await this._loadStatus();
    },

    deactivate() {
        if (this._interval) { clearInterval(this._interval); this._interval = null; }
    },

    async _loadStatus() {
        try {
            const d = await api.get('/api/v2/monitor/status');
            document.getElementById('mon-status').textContent = d.available ? 'Available' : 'Unavailable';
            document.getElementById('mon-active').textContent = d.active_sessions || 0;
        } catch { document.getElementById('mon-status').textContent = '--'; }
    },

    async startMonitor() {
        const userId = document.getElementById('mon-user').value.trim() || 'demo_user';
        try {
            const d = await api.post('/api/v2/monitor/session/start', { user_id: userId });
            this._sessionId = d.session_id;
            document.getElementById('mon-session-id').textContent = d.session_id;
            document.getElementById('mon-start-btn').classList.add('hidden');
            document.getElementById('mon-stop-btn').classList.remove('hidden');
            this._interval = setInterval(() => this._pollState(), 2000);
            toast('Monitor started', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async stopMonitor() {
        if (!this._sessionId) return;
        try {
            await api.post(`/api/v2/monitor/session/${this._sessionId}/stop`);
            toast('Monitor stopped', 'info');
        } catch {}
        this._cleanup();
    },

    async _pollState() {
        if (!this._sessionId) return;
        try {
            const d = await api.get(`/api/v2/monitor/session/${this._sessionId}/state`);
            this._renderState(d);
        } catch {}
    },

    _renderState(d) {
        const el = document.getElementById('mon-live');
        if (!el) return;
        const alerts = (d.alerts || []);
        el.innerHTML = `
            <div class="grid-3">
                <div class="metric-card">
                    <div class="stat-value mono">${d.latest_hr ?? '--'}</div>
                    <div class="stat-label">Heart Rate</div>
                </div>
                <div class="metric-card">
                    <div class="stat-value mono">${d.latest_hrv ?? '--'}</div>
                    <div class="stat-label">HRV (ms)</div>
                </div>
                <div class="metric-card">
                    <div class="stat-value mono">${d.coherence?.toFixed(2) ?? '--'}</div>
                    <div class="stat-label">Coherence</div>
                </div>
            </div>
            ${alerts.length ? `<div class="text-sm" style="margin-top:var(--space-sm);color:var(--warning)">
                ${alerts.map(a => `<div>${a.type}: ${a.message}</div>`).join('')}
            </div>` : ''}
        `;
    },

    async submitSample() {
        if (!this._sessionId) { toast('Start a monitor session first', 'warn'); return; }
        const hr = parseFloat(document.getElementById('mon-hr').value);
        const hrv = parseFloat(document.getElementById('mon-hrv').value);
        if (isNaN(hr) || isNaN(hrv)) { toast('HR and HRV required', 'warn'); return; }
        try {
            await api.post(`/api/v2/monitor/session/${this._sessionId}/sample`, {
                heart_rate: hr, hrv_ms: hrv, timestamp: new Date().toISOString()
            });
            toast('Sample recorded', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async calculateBaseline() {
        const userId = document.getElementById('mon-user').value.trim() || 'demo_user';
        try {
            const d = await api.post('/api/v2/monitor/baseline/calculate', { user_id: userId });
            const el = document.getElementById('mon-baseline');
            el.innerHTML = `<div class="card">
                <h4>Baseline</h4>
                <div class="grid-2 text-sm">
                    <div>Resting HR: <span class="mono">${d.resting_hr ?? '--'}</span></div>
                    <div>Mean HRV: <span class="mono">${d.mean_hrv ?? '--'}</span></div>
                    <div>Coherence Baseline: <span class="mono">${d.coherence_baseline?.toFixed(2) ?? '--'}</span></div>
                    <div>Samples: <span class="mono">${d.sample_count ?? 0}</span></div>
                </div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    _cleanup() {
        if (this._interval) { clearInterval(this._interval); this._interval = null; }
        this._sessionId = null;
        document.getElementById('mon-start-btn').classList.remove('hidden');
        document.getElementById('mon-stop-btn').classList.add('hidden');
        document.getElementById('mon-live').innerHTML = '<p class="text-muted">No active session</p>';
    }
};
