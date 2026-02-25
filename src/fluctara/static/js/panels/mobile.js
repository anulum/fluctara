window.mobilePanel = {
    _currentDevice: null,

    async activate() { await this.loadDevices(); },
    deactivate() {},

    async registerDevice() {
        const platform = document.getElementById('mob-platform').value;
        try {
            const d = await api.post('/api/v1/mobile/device/register', { user_id: 'demo_user', platform });
            this._currentDevice = d.device_id;
            document.getElementById('mob-device-id').textContent = d.device_id || '--';
            toast(`${platform} device registered`, 'success');
            await this.loadDevices();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadDevices() {
        try {
            const d = await api.get('/api/v1/mobile/device/user/demo_user');
            const el = document.getElementById('mob-devices');
            if (!d.devices?.length) { el.innerHTML = '<p class="text-muted">No registered devices</p>'; return; }
            el.innerHTML = d.devices.map(dev => `<div class="card" style="cursor:pointer" onclick="mobilePanel.selectDevice('${dev.device_id}')">
                <div class="flex-between">
                    <span class="mono text-sm">${dev.device_id.substring(0, 12)}...</span>
                    <span class="badge badge-blue">${dev.platform}</span>
                </div>
                <div class="text-sm text-muted" style="margin-top:2px">Last seen: ${dev.last_seen || '--'}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async selectDevice(device_id) {
        this._currentDevice = device_id;
        document.getElementById('mob-device-id').textContent = device_id;
        await this.syncStatus();
    },

    async syncStatus() {
        const device_id = this._currentDevice || document.getElementById('mob-device-id').textContent;
        if (!device_id || device_id === '--') { toast('Select a device first', 'warn'); return; }
        try {
            const d = await api.get(`/api/v1/mobile/sync/status/${device_id}`);
            document.getElementById('mob-sync').innerHTML = `<div class="card"><h4>Sync Status</h4>
                <div class="grid-2 text-sm" style="margin-top:4px">
                    <div><span class="text-muted">Last sync:</span> <span class="mono">${d.last_sync || '--'}</span></div>
                    <div><span class="text-muted">Pending:</span> <span class="mono">${d.pending_items ?? 0}</span></div>
                    <div><span class="text-muted">Status:</span> <span class="badge ${d.sync_ok ? 'badge-green' : 'badge-red'}">${d.sync_ok ? 'OK' : 'Error'}</span></div>
                    <div><span class="text-muted">Version:</span> <span class="mono">${d.app_version || '--'}</span></div>
                </div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async sendNotification() {
        const title = document.getElementById('mob-notif-title').value.trim();
        const body = document.getElementById('mob-notif-body').value.trim();
        if (!title || !body) { toast('Title and body required', 'warn'); return; }
        try {
            await api.post('/api/v1/mobile/notifications/send', { user_id: 'demo_user', title, body });
            toast('Notification sent', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
