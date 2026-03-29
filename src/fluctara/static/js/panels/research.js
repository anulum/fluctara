window.researchPanel = {
    async activate() { await Promise.all([this.loadStudies(), this.loadTemplates()]); },
    deactivate() {},

    async loadStudies() {
        try {
            const d = await api.get('/api/v1/research/studies');
            const el = document.getElementById('res-studies');
            if (!d.studies.length) { el.innerHTML = '<p class="text-muted">No studies</p>'; return; }
            el.innerHTML = d.studies.map(s => `<div class="card">
                <div class="flex-between"><h4>${s.title}</h4><span class="badge ${s.status === 'active' ? 'badge-green' : 'badge-blue'}">${s.status}</span></div>
                <div class="text-sm text-muted">PI: ${s.pi} &middot; ${s.institution}</div>
                <div class="text-sm" style="margin-top:4px">Participants: <span class="mono">${s.participant_count || 0}</span> &middot; Protocol: ${s.protocol_type}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTemplates() {
        try {
            const d = await api.get('/api/v1/research/templates');
            const el = document.getElementById('res-templates');
            el.innerHTML = d.templates.map(t => `<div class="card">
                <div class="flex-between"><h4>${t.name}</h4><span class="badge">${t.study_type}</span></div>
                <p class="text-sm text-muted">${t.description}</p>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createStudy() {
        const title = document.getElementById('res-title').value.trim();
        const pi = document.getElementById('res-pi').value.trim();
        const institution = document.getElementById('res-institution')?.value.trim() || '';
        const protocol_type = document.getElementById('res-protocol')?.value || 'observational';
        if (!title || !pi) { toast('Title and PI required', 'warn'); return; }
        try {
            await api.post('/api/v1/research/studies', { title, pi, institution, protocol_type });
            toast('Study created', 'success');
            await this.loadStudies();
        } catch (e) { toast(e.message, 'error'); }
    }
};
