window.hardwarev2Panel = {
    async activate() { await this.loadProviders(); },
    deactivate() {},

    async loadProviders() {
        try {
            const d = await api.get('/api/v1/hardwarev2/providers');
            const el = document.getElementById('hw-providers');
            el.innerHTML = (d.providers || []).map(p => `<div class="card">
                <div class="flex-between">
                    <h4>${p.name || p.provider_id}</h4>
                    <span class="badge">${p.auth_method}</span>
                </div>
                <div class="text-sm" style="margin-top:4px">${(p.features || []).join(' &middot; ')}</div>
                <div class="text-sm text-muted" style="margin-top:2px">Accuracy: <span class="mono">${p.accuracy}</span></div>
                <div style="margin-top:8px">
                    <button class="btn btn-sm btn-primary" onclick="hardwarev2Panel.connectDevice('${p.provider_id}')">Connect</button>
                </div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async connectDevice(provider) {
        const token = document.getElementById('hw-token').value.trim();
        if (!token) { toast('Access token required', 'warn'); return; }
        try {
            await api.post(`/api/v1/hardwarev2/providers/${provider}/connect`, { user_id: 'demo_user', access_token: token });
            toast(`${provider} connected`, 'success');
            await this.loadProviders();
        } catch (e) { toast(e.message, 'error'); }
    },

    async disconnectDevice(provider) {
        try {
            await api.post(`/api/v1/hardwarev2/providers/${provider}/disconnect?user_id=demo_user`);
            toast(`${provider} disconnected`, 'info');
            await this.loadProviders();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadOuraData() {
        try {
            const d = await api.get('/api/v1/hardwarev2/oura/readiness?user_id=demo_user');
            document.getElementById('hw-oura').innerHTML = `<div class="card"><h4>Oura Readiness</h4>
                <div class="grid-2 text-sm" style="margin-top:4px">
                    <div><span class="text-muted">Score:</span> <span class="mono">${d.readiness_score ?? '--'}</span></div>
                    <div><span class="text-muted">HRV:</span> <span class="mono">${d.hrv_balance ?? '--'}</span></div>
                    <div><span class="text-muted">Recovery:</span> <span class="mono">${d.recovery_index ?? '--'}</span></div>
                    <div><span class="text-muted">Sleep:</span> <span class="mono">${d.sleep_balance ?? '--'}</span></div>
                </div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadWhoopData() {
        try {
            const d = await api.get('/api/v1/hardwarev2/whoop/recovery?user_id=demo_user');
            document.getElementById('hw-whoop').innerHTML = `<div class="card"><h4>WHOOP Recovery</h4>
                <div class="grid-2 text-sm" style="margin-top:4px">
                    <div><span class="text-muted">Score:</span> <span class="mono">${d.recovery_score_pct ?? '--'}%</span></div>
                    <div><span class="text-muted">HRV:</span> <span class="mono">${d.hrv_ms ?? '--'} ms</span></div>
                    <div><span class="text-muted">RHR:</span> <span class="mono">${d.resting_hr ?? '--'} bpm</span></div>
                    <div><span class="text-muted">Strain:</span> <span class="mono">${d.strain_yesterday ?? '--'}</span></div>
                </div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadGarminData() {
        try {
            const d = await api.get('/api/v1/hardwarev2/garmin/body-battery?user_id=demo_user');
            document.getElementById('hw-garmin').innerHTML = `<div class="card"><h4>Garmin Body Battery</h4>
                <div class="grid-2 text-sm" style="margin-top:4px">
                    <div><span class="text-muted">Level:</span> <span class="mono">${d.body_battery ?? '--'}</span></div>
                    <div><span class="text-muted">Stress:</span> <span class="mono">${d.stress_level ?? '--'}</span></div>
                    <div><span class="text-muted">Steps:</span> <span class="mono">${d.steps_today ?? '--'}</span></div>
                    <div><span class="text-muted">Intensity:</span> <span class="mono">${d.intensity_minutes ?? '--'} min</span></div>
                </div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadAllData() {
        await Promise.allSettled([
            this.loadOuraData(),
            this.loadWhoopData(),
            this.loadGarminData(),
        ]);
    },

    async syncAll() {
        try {
            const d = await api.post('/api/v1/hardwarev2/sync', { user_id: 'demo_user' });
            toast(`Synced ${d.synced_providers ?? 0} providers`, 'success');
            await this.loadAllData();
        } catch (e) { toast(e.message, 'error'); }
    }
};
