window.fnirsPanel = {
    async activate() {
        await Promise.all([this.loadDevices(), this.loadProtocols()]);
    },
    deactivate() {},

    async loadDevices() {
        try {
            const d = await api.get('/api/v1/fnirs/devices/supported');
            document.getElementById('fn-devices').innerHTML = d.devices.map(dev => `
                <div class="card">
                    <div class="flex-between">
                        <h4>${dev.name}</h4>
                        <span class="badge badge-blue">${dev.type}</span>
                    </div>
                    <div class="text-sm text-muted">${dev.channels} ch &middot; ${dev.sampling_rate} Hz</div>
                    <div class="text-sm text-muted">${dev.description}</div>
                    <button class="btn btn-sm" style="margin-top:var(--space-sm)"
                        onclick="fnirsPanel.connectDevice('${dev.type}', '${dev.id}')">Connect</button>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadProtocols() {
        try {
            const d = await api.get('/api/v1/fnirs/protocols');
            const sel = document.getElementById('fn-protocol');
            sel.innerHTML = d.protocols.map(p => `<option value="${p.id}">${p.name}</option>`).join('');
            document.getElementById('fn-protocol-list').innerHTML = d.protocols.map(p =>
                `<div class="flex-between text-sm" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span>${p.name}</span>
                    <span class="text-muted">${p.duration_min} min</span>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async connectDevice(device_type, device_id) {
        try {
            const d = await api.post('/api/v1/fnirs/device/connect', { device_type, device_id });
            document.getElementById('fn-device-id').value = d.device_id;
            toast(`Connected: ${d.device_id}`, 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async startSession() {
        const device_id = document.getElementById('fn-device-id').value.trim();
        const protocol  = document.getElementById('fn-protocol').value;
        if (!device_id) { toast('Connect a device first', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/fnirs/session/start', { device_id, user_id: 'demo_user', protocol });
            document.getElementById('fn-session-id').textContent = d.session_id;
            toast('fNIRS session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadRegions() {
        try {
            const d = await api.get('/api/v1/fnirs/regions');
            document.getElementById('fn-regions').innerHTML = d.regions.map(r =>
                `<div class="card">
                    <div class="flex-between"><span class="text-sm">${r.name}</span><span class="badge">${r.hemisphere}</span></div>
                    <div class="text-sm text-muted">${r.function}</div>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInfo() {
        try {
            const d = await api.get('/api/v1/fnirs/info/hemodynamics');
            document.getElementById('fn-info').innerHTML = `<div class="card">
                <h4>${d.title}</h4>
                <p class="text-sm text-muted">${d.summary}</p>
                ${d.key_points ? d.key_points.map(p => `<div class="text-sm" style="padding:2px 0">&bull; ${p}</div>`).join('') : ''}
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
