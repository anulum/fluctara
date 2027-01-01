// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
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
            if (sel) sel.replaceChildren(...d.protocols.map(p => new Option(p.id, p.id)));
            document.getElementById('fn-protocols').replaceChildren(...d.protocols.map(p =>
                panelNode('div', 'flex-between text-sm list-entry',
                    panelNode('span', '', p.id), panelNode('span', 'text-muted', p.description))));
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
            document.getElementById('fn-regions').replaceChildren(...d.regions.map(r =>
                panelNode('div', 'card', panelNode('div', 'text-sm', r.name),
                    panelNode('div', 'text-sm text-muted', r.id))));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInfo() {
        try {
            const d = await api.get('/api/v1/fnirs/info');
            const factors = Object.entries(d.dpf_values || {}).map(([k, v]) => `${k}nm=${v}`).join(', ');
            document.getElementById('fn-info').replaceChildren(panelNode('div', 'card',
                panelNode('h4', '', 'fNIRS System Info'),
                panelNode('div', 'text-sm',
                    `Devices: ${d.supported_devices} · Protocols: ${d.protocols} · Regions: ${d.brain_regions}`),
                panelNode('div', 'text-sm text-muted spaced', 'DPF: ', factors)));
        } catch (e) { toast(e.message, 'error'); }
    }
};
