window.protocolsPanel = {
    async activate() { await this.loadTypes(); },
    deactivate() {},

    async loadTypes() {
        try {
            const d = await api.get('/api/v1/protocols/types');
            const el = document.getElementById('proto-types');
            el.innerHTML = d.types.map(t => `
                <div class="card protocol-card" onclick="protocolsPanel.selectProtocol('${t}')">
                    <h3>${t.charAt(0).toUpperCase() + t.slice(1)}</h3>
                    <p class="text-sm text-muted">Click for details</p>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async selectProtocol(type) {
        try {
            const info = await api.get(`/api/v1/protocols/info/${type}`);
            const el = document.getElementById('proto-info');
            el.innerHTML = `<div class="card">
                <h3>${info.name}</h3>
                <div class="grid-2" style="margin-top:var(--space-sm)">
                    <div><span class="text-sm text-muted">Duration:</span> <span class="mono">${info.duration_minutes} min</span></div>
                    <div><span class="text-sm text-muted">Frequency:</span> <span class="mono">${info.frequency || '--'}</span></div>
                </div>
                ${info.references ? `<div style="margin-top:var(--space-sm)"><span class="text-sm text-muted">References:</span><ul class="text-sm">${info.references.map(r => `<li>${r}</li>`).join('')}</ul></div>` : ''}
                ${info.contraindications ? `<div style="margin-top:var(--space-sm)"><span class="text-sm text-muted">Contraindications:</span><ul class="text-sm">${info.contraindications.map(c => `<li>${c}</li>`).join('')}</ul></div>` : ''}
                <button class="btn btn-primary" style="margin-top:var(--space-md)" onclick="protocolsPanel.generate('${type}')">Generate Audio</button>
            </div>`;
            document.getElementById('proto-selected').value = type;
        } catch (e) { toast(e.message, 'error'); }
    },

    async generate(type) {
        try {
            const dur = parseFloat(document.getElementById('proto-duration').value) || 5;
            const d = await api.post(`/api/v1/protocols/${type}/generate`, { duration_s: dur });
            const el = document.getElementById('proto-result');
            el.innerHTML = `<div class="card"><h4>Generated</h4><pre class="mono text-sm">${JSON.stringify(d, null, 2)}</pre></div>`;
            toast(`${type} audio generated`, 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async startSession() {
        const type = document.getElementById('proto-selected').value || 'gamma';
        try {
            const d = await api.post('/api/v1/protocols/sessions/start', { protocol_type: type });
            document.getElementById('proto-session-id').textContent = d.session_id;
            toast('Protocol session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async stopSession() {
        const sid = document.getElementById('proto-session-id').textContent;
        if (!sid || sid === '--') { toast('No active session', 'warn'); return; }
        try {
            await api.post(`/api/v1/protocols/sessions/${sid}/stop`);
            toast('Session stopped', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
