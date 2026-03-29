window.expansionPanel = {
    async activate() { await this.loadProtocols(); },
    deactivate() {},

    async loadProtocols() {
        try {
            const d = await api.get('/api/v1/expansion/protocols');
            const el = document.getElementById('exp-protocols');
            el.innerHTML = d.protocols.map(p => `<div class="card protocol-card" onclick="expansionPanel.selectProtocol('${p.id}')">
                <h3>${p.name}</h3>
                <p class="text-sm text-muted">${p.description}</p>
                <div class="text-sm" style="margin-top:4px">
                    <span class="mono">${p.frequency_range[0]}-${p.frequency_range[1]} Hz</span> &middot; ${p.duration_minutes} min
                </div>
                ${p.references ? `<div class="text-sm text-muted" style="margin-top:2px">${p.references.join('; ')}</div>` : ''}
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async selectProtocol(id) {
        document.getElementById('exp-selected').value = id;
        try {
            const d = await api.post(`/api/v1/expansion/protocols/${id}/params?intensity=0.5`);
            document.getElementById('exp-params').innerHTML = `
                <div class="grid-2">
                    <div><span class="text-sm text-muted">Target Hz:</span> <span class="mono">${d.target_frequency_hz}</span></div>
                    <div><span class="text-sm text-muted">Carrier Hz:</span> <span class="mono">${d.carrier_frequency_hz}</span></div>
                    <div><span class="text-sm text-muted">Duration:</span> <span class="mono">${d.duration_minutes} min</span></div>
                    <div><span class="text-sm text-muted">Intensity:</span> <span class="mono">${d.intensity}</span></div>
                </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async startSession() {
        const protocol = document.getElementById('exp-selected').value;
        if (!protocol) { toast('Select a protocol first', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/expansion/sessions/start', { protocol });
            document.getElementById('exp-session-id').textContent = d.session_id;
            toast('Session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async recordPain() {
        const sid = document.getElementById('exp-session-id').textContent;
        if (!sid || sid === '--') { toast('No active session', 'warn'); return; }
        const score = parseFloat(document.getElementById('exp-pain').value);
        try {
            const d = await api.post(`/api/v1/expansion/sessions/${sid}/pain`, { score });
            document.getElementById('exp-scores').textContent = `Pain: ${d.pain_scores.join(', ')}`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async recordAnxiety() {
        const sid = document.getElementById('exp-session-id').textContent;
        if (!sid || sid === '--') { toast('No active session', 'warn'); return; }
        const score = parseFloat(document.getElementById('exp-anxiety').value);
        try {
            const d = await api.post(`/api/v1/expansion/sessions/${sid}/anxiety`, { score });
            document.getElementById('exp-scores').textContent += ` | Anxiety: ${d.anxiety_scores.join(', ')}`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async stopSession() {
        const sid = document.getElementById('exp-session-id').textContent;
        if (!sid || sid === '--') return;
        try {
            await api.post(`/api/v1/expansion/sessions/${sid}/stop?notes=completed`);
            toast('Session stopped', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
