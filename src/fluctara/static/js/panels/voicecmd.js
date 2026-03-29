window.voicecmdPanel = {
    async activate() { await Promise.all([this.loadSuggestions(), this.loadCategories(), this.loadHistory()]); },
    deactivate() {},

    async loadSuggestions() {
        try {
            const d = await api.get('/api/v1/voice/suggest');
            const el = document.getElementById('vc-suggestions');
            el.innerHTML = d.suggestions.map(s => `<span class="badge" style="margin:2px;cursor:pointer" onclick="voicecmdPanel.fillCommand('${s.text}')">${s.text}</span>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadCategories() {
        try {
            const d = await api.get('/api/v1/voice/categories');
            const el = document.getElementById('vc-categories');
            el.innerHTML = d.categories.map(c => `<span class="badge badge-blue" style="margin:2px">${c}</span>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadHistory() {
        try {
            const d = await api.get('/api/v1/voice/history');
            const el = document.getElementById('vc-history');
            if (!d.history.length) { el.innerHTML = '<p class="text-muted">No command history</p>'; return; }
            el.innerHTML = d.history.map(c => `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                <span class="mono text-sm">${c.raw_text}</span>
                <span class="badge">${c.intent}</span>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    fillCommand(text) { document.getElementById('vc-input').value = text; },

    async processCommand() {
        const text = document.getElementById('vc-input').value.trim();
        if (!text) { toast('Enter a command', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/voice/command', { text });
            document.getElementById('vc-response').innerHTML = `<div class="card">
                <div class="flex-between"><h4>Response</h4><span class="badge badge-green">${d.intent}</span></div>
                <p class="text-sm" style="margin-top:4px">${d.response}</p>
                ${d.confidence ? `<div class="text-sm text-muted">Confidence: ${(d.confidence * 100).toFixed(0)}%</div>` : ''}
            </div>`;
            await this.loadHistory();
        } catch (e) { toast(e.message, 'error'); }
    }
};
