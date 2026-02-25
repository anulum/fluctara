window.researchcollabPanel = {
    async activate() { await Promise.all([this.loadDSAs(), this.loadActivity()]); },
    deactivate() {},

    async loadDSAs() {
        try {
            const d = await api.get('/api/v1/researchcollab/dsas');
            const el = document.getElementById('rc-dsas');
            if (!d.dsas.length) { el.innerHTML = '<p class="text-muted">No data sharing agreements</p>'; return; }
            el.innerHTML = d.dsas.map(a => `<div class="card">
                <div class="flex-between"><h4>${a.provider} &rarr; ${a.recipient}</h4>
                    <span class="badge ${a.status === 'active' ? 'badge-green' : a.status === 'pending' ? 'badge-blue' : 'badge-red'}">${a.status}</span></div>
                <div class="text-sm text-muted">Study: ${a.study_id} &middot; Sites: ${a.site_count || 0}</div>
                <div class="text-sm mono" style="margin-top:4px">${a.terms || ''}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadActivity() {
        try {
            const d = await api.get('/api/v1/researchcollab/activity');
            const el = document.getElementById('rc-activity');
            if (!d.activities.length) { el.innerHTML = '<p class="text-muted">No recent activity</p>'; return; }
            el.innerHTML = d.activities.map(a => `<div class="text-sm" style="padding:4px 0;border-bottom:1px solid var(--border)">
                <span class="badge">${a.type}</span> <span class="mono">${a.actor}</span> &mdash; ${a.description}
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createDSA() {
        const study_id = document.getElementById('rc-study').value.trim();
        const provider = document.getElementById('rc-provider').value.trim();
        const recipient = document.getElementById('rc-recipient').value.trim();
        const terms = document.getElementById('rc-terms')?.value.trim() || '';
        if (!study_id || !provider || !recipient) { toast('Study, provider, and recipient required', 'warn'); return; }
        try {
            await api.post('/api/v1/researchcollab/dsas', { study_id, provider, recipient, terms });
            toast('DSA created', 'success');
            await this.loadDSAs();
        } catch (e) { toast(e.message, 'error'); }
    }
};
