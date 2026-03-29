window.hubPanel = {
    async activate() { await this.loadPartners(); await this.loadTemplates(); },
    deactivate() {},

    async loadPartners() {
        try {
            const d = await api.get('/api/v1/hub/partners');
            const el = document.getElementById('hub-partners');
            if (!d.partners.length) { el.innerHTML = '<p class="text-muted">No partners registered</p>'; return; }
            el.innerHTML = d.partners.map(p => `<div class="card">
                <div class="flex-between"><h4>${p.name}</h4><span class="badge badge-blue">${p.tier}</span></div>
                <div class="text-sm text-muted">Rate limit: ${p.rate_limit}/hr &middot; Webhooks: ${p.webhooks.length}</div>
                <div class="mono text-sm" style="margin-top:4px">API Key: ${p.api_key.substring(0, 16)}...</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async registerPartner() {
        const name = document.getElementById('hub-partner-name').value.trim();
        const tier = document.getElementById('hub-partner-tier').value;
        if (!name) { toast('Name required', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/hub/partners', { name, tier });
            toast(`Partner registered: ${d.name}`, 'success');
            await this.loadPartners();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTemplates() {
        try {
            const d = await api.get('/api/v1/hub/templates');
            const el = document.getElementById('hub-templates');
            el.innerHTML = d.templates.map(t => `<div class="card">
                <div class="flex-between"><h4>${t.name}</h4><span class="badge">${t.category}</span></div>
                <p class="text-sm text-muted">${t.description}</p>
                <code class="text-sm mono" style="display:block;margin-top:4px;color:var(--accent-cyan)">${t.example_code}</code>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    }
};
