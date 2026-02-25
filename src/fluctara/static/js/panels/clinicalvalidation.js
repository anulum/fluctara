window.clinicalvalidationPanel = {
    async activate() {
        await Promise.all([this.loadDashboard(), this.loadStudies()]);
        await Promise.all([this.loadInstruments(), this.loadRandomizationMethods()]);
    },
    deactivate() {},

    async loadDashboard() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/dashboard/overview');
            document.getElementById('cv-dashboard').innerHTML = `<div class="grid-3">
                <div><span class="text-sm text-muted">Total Studies</span><div class="mono">${d.total_studies ?? 0}</div></div>
                <div><span class="text-sm text-muted">Active</span><div class="mono" style="color:var(--success)">${d.active_studies ?? 0}</div></div>
                <div><span class="text-sm text-muted">Enrolled</span><div class="mono">${d.total_enrolled ?? 0}</div></div>
                <div><span class="text-sm text-muted">Completed</span><div class="mono">${d.completed_studies ?? 0}</div></div>
                <div><span class="text-sm text-muted">Avg N</span><div class="mono">${(d.avg_target_n ?? 0).toFixed(0)}</div></div>
                <div><span class="text-sm text-muted">Publications</span><div class="mono">${d.publications ?? 0}</div></div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadStudies() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/studies');
            const statusColor = s => ({ active: 'badge-green', completed: 'badge-blue', recruiting: 'badge-blue', paused: 'badge-red' }[s] ?? '');
            document.getElementById('cv-studies').innerHTML = d.studies.map(s =>
                `<div class="card">
                    <div class="flex-between">
                        <h4>${s.title}</h4>
                        <span class="badge ${statusColor(s.status)}">${s.status}</span>
                    </div>
                    <div class="text-sm text-muted">N=${s.target_n} &middot; ${s.blinding} &middot; ${s.randomization}</div>
                    <div class="text-sm">${s.primary_endpoints}</div>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInstruments() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/instruments');
            document.getElementById('cv-instruments').innerHTML = d.instruments.map(i =>
                `<div class="flex-between text-sm" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span>${i.name}</span>
                    <span class="badge">${i.domain}</span>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadRandomizationMethods() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/randomization/methods');
            const sel = document.getElementById('cv-randomization');
            sel.innerHTML = d.methods.map(m => `<option value="${m.id}">${m.name}</option>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createStudy() {
        const title              = document.getElementById('cv-title').value.trim();
        const primary_endpoints  = document.getElementById('cv-endpoints').value.trim();
        const blinding           = document.getElementById('cv-blinding').value;
        const randomization      = document.getElementById('cv-randomization').value;
        const target_n           = parseInt(document.getElementById('cv-target-n').value, 10);
        if (!title || !primary_endpoints) { toast('Title and endpoints required', 'warn'); return; }
        try {
            await api.post('/api/v1/clinicalvalidation/studies', { title, primary_endpoints, blinding, randomization, target_n });
            toast('Study created', 'success');
            await this.loadStudies();
            await this.loadDashboard();
        } catch (e) { toast(e.message, 'error'); }
    }
};
