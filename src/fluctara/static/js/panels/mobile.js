// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Mobile device records and simulated notifications

window.mobilePanel = {
    _visit: null,

    /** Start a fresh owner view and clear any pending selection on departure. */
    async activate() {
        this._visit = {};
        await this.loadDevices();
    },

    deactivate() {
        this._visit = null;
        document.getElementById('mob-device-id').textContent = '--';
        document.getElementById('mob-sync').replaceChildren();
        document.getElementById('mob-devices').replaceChildren();
    },

    async registerDevice() {
        const visit = this._visit;
        const platform = document.getElementById('mob-platform').value;
        try {
            const d = await api.post('/api/v1/mobile/device/register', { platform });
            if (this._visit !== visit) return;
            document.getElementById('mob-device-id').textContent = d.device_id;
            document.getElementById('mob-sync').textContent = 'Select the device to check its sync status.';
            toast(`${platform} device registered`, 'success');
            await this.loadDevices();
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Use the signed-in owner's device list and keep record IDs out of the HTML. */
    async loadDevices() {
        const list = panelNode('div', '', 'Loading devices…');
        document.getElementById('mob-devices').replaceChildren(list);
        try {
            const { devices } = await api.get('/api/v1/mobile/device/user');
            replacePanelList(list, devices.map(device => panelButton('card panel-choice',
                () => this.selectDevice(device.device_id),
                panelNode('span', 'flex-between',
                    panelNode('span', 'mono text-sm', device.device_id),
                    panelNode('span', 'badge badge-blue', device.platform)),
                panelNode('span', 'text-sm text-muted', `Last active: ${device.last_active}`))), 'No registered devices');
        } catch { list.textContent = 'Could not load devices.'; }
    },

    /** A delayed sync result writes only to its own device's view. */
    async selectDevice(id) {
        document.getElementById('mob-device-id').textContent = id;
        const view = panelNode('div', 'text-sm', 'Checking sync status…');
        document.getElementById('mob-sync').replaceChildren(view);
        try {
            const d = await api.get(`/api/v1/mobile/sync/status/${encodeURIComponent(id)}`);
            view.replaceChildren(
                panelNode('div', '', 'Last queued item: ', d.last_sync_attempt || '--'),
                panelNode('div', '', 'Pending: ', d.pending_count),
                panelNode('div', '', 'Total queued: ', d.total_queued));
        } catch { view.textContent = 'Sync status unavailable.'; }
    },

    async sendNotification() {
        const title = document.getElementById('mob-notif-title').value.trim();
        const body = document.getElementById('mob-notif-body').value.trim();
        if (!title || !body) { toast('Title and body required', 'warn'); return; }
        try {
            await api.post('/api/v1/mobile/notifications/send', { title, body });
            toast('Simulated notification recorded', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
