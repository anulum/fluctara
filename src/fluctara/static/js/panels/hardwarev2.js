window.hardwarev2Panel = {
    async activate() { await this.loadProviders(); },
    deactivate() {},

    async loadProviders() {
        try {
            const d = await api.get('/api/v1/hardwarev2/providers');
            const el = document.getElementById('hw-providers');
            el.innerHTML = (d.providers || []).map(p => `<div class="card">
                <div class="flex-between">
                    <h4>${p.display_name || p.id}</h4>
                    <span class="badge ${p.connected ? 'badge-green' : ''}">${p.connected ? 'Connected' : 'Not connected'}</span>
                </div>
                <p class="text-sm text-muted">${p.description || ''}</p>
                <div class="text-sm" style="margin-top:4px">${(p.metrics || []).join(' &middot; ')}</div>
                <div style="margin-top:8px">
                    <button class="btn btn-sm btn-primary" onclick="hardwarev2Panel.connectDevice('${p.id}')">Connect</button>
                    ${p.connected ? `<button class="btn btn-sm" style="margin-left:6px" onclick="hardwarev2Panel.disconnectDevice('${p.id}')">Disconnect</button>` : ''}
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
                    <div><span class="text-muted">Score:</span> <span class="mono">${d.recovery_score ?? '--'}%</span></div>
                    <div><span class="text-muted">HRV:</span> <span class="mono">${d.hrv_rmssd_ms ?? '--'} ms</span></div>
                    <div><span class="text-muted">RHR:</span> <span class="mono">${d.resting_hr ?? '--'} bpm</span></div>
                    <div><span class="text-muted">Strain:</span> <span class="mono">${d.strain ?? '--'}</span></div>
                </div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
