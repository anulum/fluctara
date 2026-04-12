window.devicesPanel = {
    _ws: null,

    async activate() {
        await this._loadCatalog();
        await this._refreshStatus();
        this._ws = new FluctaraWS('/ws/devices').connect();
        this._ws.on('connected', (d) => { toast(`${d.device_type} connected`, 'success'); this._refreshStatus(); });
        this._ws.on('disconnected', () => { toast('Device disconnected', 'info'); this._refreshStatus(); });
        this._ws.on('eeg_data', (d) => this._onEEGData(d));
        this._ws.on('status', (d) => this._renderConnections(d.connections || {}));
    },

    deactivate() { if (this._ws) this._ws.close(); },

    async _loadCatalog() {
        try {
            const d = await api.get('/api/v1/devices/catalog');
            const grid = document.getElementById('dev-catalog');
            const devices = d.devices || d;
            grid.innerHTML = Object.entries(devices).map(([key, dev]) => `
                <div class="protocol-card" data-type="${key}">
                    <h3>${dev.display_name || key}</h3>
                    <div class="meta">${dev.category || 'device'} &middot; ${dev.sample_rate || '?'} Hz</div>
                    <button class="btn btn-sm btn-primary" style="margin-top:8px" onclick="devicesPanel.connect('${key}')">Connect</button>
                </div>
            `).join('');
        } catch (e) { toast('Failed to load device catalog', 'error'); }
    },

    async connect(deviceType) {
        try {
            const res = await api.post('/api/v1/devices/connect', { device_type: deviceType });
            toast(`Connected: ${res.device_id}`, 'success');
            await this._refreshStatus();
        } catch (e) { toast(e.message, 'error'); }
    },

    async disconnect(deviceId) {
        try {
            await api.post('/api/v1/devices/disconnect', { device_id: deviceId });
            toast('Disconnected', 'info');
            await this._refreshStatus();
        } catch (e) { toast(e.message, 'error'); }
    },

    async _refreshStatus() {
        try {
            const d = await api.get('/api/v1/devices/status');
            this._renderConnections(d.connections || {});
        } catch {}
    },

    _renderConnections(conns) {
        const el = document.getElementById('dev-connections');
        const entries = Object.entries(conns);
        if (!entries.length) { el.innerHTML = '<p class="text-muted">No devices connected</p>'; return; }
        el.innerHTML = `<table><thead><tr><th>ID</th><th>Type</th><th>Samples</th><th></th></tr></thead><tbody>` +
            entries.map(([id, c]) => `<tr>
                <td class="mono text-sm">${id.substring(0, 8)}</td>
                <td>${c.display_name || c.device_type}</td>
                <td class="mono">${c.samples_received ?? 0}</td>
                <td><button class="btn btn-sm btn-danger" onclick="devicesPanel.disconnect('${id}')">Disconnect</button></td>
            </tr>`).join('') + '</tbody></table>';
    },

    _onEEGData(d) {
        const el = document.getElementById('dev-live-data');
        if (!el) return;
        const channels = d.eeg_channels || [];
        const hr = d.hr_rr_ms;
        let text = channels.length ? `EEG: ${channels.length} ch, last: [${channels[0]?.slice(-3).map(v => v?.toFixed(1)).join(', ') || ''}...]` : '';
        if (hr) text += ` | HR RR: ${hr.toFixed(0)}ms`;
        el.textContent = text || '--';
    },

    // ── Wearable integration: Huawei, Terra, EmotiBit, Dexcom ──
    async loadWearableProviders() {
        try {
            const d = await api.get('/api/v1/hardwarev2/providers');
            const el = document.getElementById('dev-wearables');
            if (!el) return;
            el.innerHTML = (d.providers || []).map(p => `
                <div class="card" style="margin-bottom:4px">
                    <div class="flex-between">
                        <div>
                            <strong>${p.name || p.provider_id}</strong>
                            <span class="badge" style="margin-left:4px">${p.auth_method || 'oauth'}</span>
                        </div>
                        <button class="btn btn-sm btn-primary" onclick="devicesPanel.connectWearable('${p.provider_id}')">Pair</button>
                    </div>
                    <div class="text-sm text-muted">${(p.features || []).join(' · ')}</div>
                </div>
            `).join('') || '<p class="text-muted">No wearable providers available</p>';
        } catch (e) { toast(e.message, 'error'); }
    },

    async connectWearable(providerId) {
        const token = prompt('Enter access token for ' + providerId);
        if (!token) return;
        try {
            await api.post(`/api/v1/hardwarev2/providers/${providerId}/connect`, { user_id: 'demo_user', access_token: token });
            toast(`${providerId} paired`, 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadBatteryStatus() {
        try {
            const d = await api.get('/api/v1/devices/status');
            const conns = d.connections || {};
            const el = document.getElementById('dev-battery');
            if (!el) return;
            const entries = Object.entries(conns);
            if (!entries.length) { el.innerHTML = '<p class="text-muted">No devices</p>'; return; }
            el.innerHTML = entries.map(([id, c]) => {
                const bat = c.battery_pct ?? '--';
                const color = bat > 50 ? 'var(--success)' : bat > 20 ? 'var(--warning)' : 'var(--danger)';
                return `<div class="flex-between text-sm" style="padding:2px 0">
                    <span>${c.display_name || c.device_type}</span>
                    <span class="mono" style="color:${color}">${bat}%</span>
                </div>`;
            }).join('');
        } catch {}
    }
};
