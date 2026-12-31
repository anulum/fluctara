// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Optical sensor reference records

window.fnirsPanel = {
    async activate() {
        await Promise.all([this.loadDevices(), this.loadProtocols()]);
    },
    deactivate() {},

    /** Populate the record selector and attach a separate action to each specification. */
    async loadDevices() {
        try {
            const { devices } = await api.get('/api/v1/fnirs/device/supported');
            const select = document.getElementById('fn-device-type');
            select.replaceChildren(...devices.map(dev => new Option(dev.name, dev.id)));
            const connect = document.querySelector('#panel-fnirs [data-action="connectDevice"]');
            connect.disabled = !devices.length;
            document.getElementById('fn-devices').replaceChildren(...devices.map(dev =>
                panelNode('div', 'card',
                    panelNode('div', 'flex-between',
                        panelNode('h4', '', dev.name), panelNode('span', 'badge badge-blue', dev.id)),
                    panelNode('div', 'text-sm text-muted',
                        `${dev.config.channels} ch · ${dev.config.sampling_rate} Hz`),
                    panelButton('btn btn-sm action-row', () => this.connectDevice(dev.id), 'Connect'))
            ));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadProtocols() {
        try {
            const d = await api.get('/api/v1/fnirs/protocols');
            const sel = document.getElementById('fn-protocol');
            if (sel) sel.innerHTML = d.protocols.map(p => `<option value="${p.id}">${p.id}</option>`).join('');
            document.getElementById('fn-protocols').innerHTML = d.protocols.map(p =>
                `<div class="flex-between text-sm" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span>${p.id}</span>
                    <span class="text-muted">${p.description}</span>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    /** The server creates an account record and returns its ID. No hardware is opened. */
    async connectDevice(device = document.getElementById('fn-device-type').value) {
        try {
            const d = await api.post('/api/v1/fnirs/device/connect', { device });
            document.getElementById('fn-device-id').value = d.id;
            document.getElementById('fn-device-type').value = device;
            toast(`Device record created: ${d.id}`, 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async startSession() {
        const device = document.getElementById('fn-device-id').value.trim();
        const protocol = document.getElementById('fn-protocol').value;
        if (!device) { toast('Connect a device first', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/fnirs/session/start', { device, user_id: 'demo_user', protocol });
            document.getElementById('fn-session-id').textContent = d.id;
            toast('fNIRS session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadRegions() {
        try {
            const d = await api.get('/api/v1/fnirs/regions');
            document.getElementById('fn-regions').innerHTML = d.regions.map(r =>
                `<div class="card">
                    <div class="text-sm">${r.name}</div>
                    <div class="text-sm text-muted">${r.id}</div>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInfo() {
        try {
            const d = await api.get('/api/v1/fnirs/info');
            document.getElementById('fn-info').innerHTML = `<div class="card">
                <h4>fNIRS System Info</h4>
                <div class="text-sm">Devices: ${d.supported_devices} &middot; Protocols: ${d.protocols} &middot; Regions: ${d.brain_regions}</div>
                <div class="text-sm text-muted" style="margin-top:var(--space-sm)">DPF: ${Object.entries(d.dpf_values || {}).map(([k, v]) => `${k}nm=${v}`).join(', ')}</div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
