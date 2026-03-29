window.researchcollabPanel = {
    async activate() { await Promise.all([this.loadDSAs(), this.loadActivity()]); },
    deactivate() {},

    async loadDSAs() {
        try {
            const d = await api.get('/api/v1/researchcollab/dsa');
            const el = document.getElementById('rc-dsas');
            if (!d.dsas.length) { el.innerHTML = '<p class="text-muted">No data sharing agreements</p>'; return; }
            el.innerHTML = d.dsas.map(a => `<div class="card">
                <div class="flex-between"><h4>${a.title}</h4>
                    <span class="badge ${a.status === 'active' ? 'badge-green' : a.status === 'draft' ? 'badge-blue' : 'badge-red'}">${a.status}</span></div>
                <div class="text-sm text-muted">Study: ${a.study_id} &middot; Parties: ${(a.parties || []).join(', ')}</div>
                <div class="text-sm mono" style="margin-top:4px">${a.purpose || ''}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadActivity() {
        try {
            const d = await api.get('/api/v1/researchcollab/activity');
            const el = document.getElementById('rc-activity');
            if (!d.activity.length) { el.innerHTML = '<p class="text-muted">No recent activity</p>'; return; }
            el.innerHTML = d.activity.map(a => `<div class="text-sm" style="padding:4px 0;border-bottom:1px solid var(--border)">
                <span class="badge">${a.activity_type}</span> <span class="mono">${a.actor}</span> &mdash; ${a.summary}
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createDSA() {
        const study_id = document.getElementById('rc-study').value.trim();
        const title = document.getElementById('rc-provider').value.trim();
        const recipient = document.getElementById('rc-recipient').value.trim();
        const purpose = document.getElementById('rc-terms')?.value.trim() || '';
        if (!study_id || !title || !recipient) { toast('Study, title, and party required', 'warn'); return; }
        try {
            await api.post('/api/v1/researchcollab/dsa', { study_id, title, parties: [title, recipient], purpose });
            toast('DSA created', 'success');
            await this.loadDSAs();
        } catch (e) { toast(e.message, 'error'); }
    }
};
