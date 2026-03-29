window.clinicalvalidationPanel = {
    async activate() {
        await Promise.all([this.loadDashboard(), this.loadStudies()]);
        await Promise.all([this.loadInstruments(), this.loadRandomizationMethods()]);
    },
    deactivate() {},

    async loadDashboard() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/dashboard/overview');
            const phases = Object.entries(d.studies_by_phase || {}).map(([k, v]) => `${k}: ${v}`).join(', ');
            document.getElementById('cv-dashboard').innerHTML = `<div class="grid-3">
                <div><span class="text-sm text-muted">Total Studies</span><div class="mono">${d.total_studies ?? 0}</div></div>
                <div><span class="text-sm text-muted">Participants</span><div class="mono">${d.total_participants ?? 0}</div></div>
                <div><span class="text-sm text-muted">Adverse Events</span><div class="mono">${d.total_aes ?? 0}</div></div>
            </div>
            ${phases ? `<div class="text-sm text-muted" style="margin-top:var(--space-sm)">By phase: ${phases}</div>` : ''}`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadStudies() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/studies');
            const phaseColor = p => ({ design: '', recruitment: 'badge-blue', intervention: 'badge-green', completed: 'badge-blue', analysis: 'badge-green' }[p] ?? '');
            document.getElementById('cv-studies').innerHTML = d.studies.map(s =>
                `<div class="card">
                    <div class="flex-between">
                        <h4>${s.title}</h4>
                        <span class="badge ${phaseColor(s.phase)}">${s.phase}</span>
                    </div>
                    <div class="text-sm text-muted">N=${s.target_n} &middot; ${s.blinding} &middot; ${s.randomization}</div>
                    <div class="text-sm">${Array.isArray(s.primary_endpoints) ? s.primary_endpoints.join(', ') : s.primary_endpoints}</div>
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
            if (sel) sel.innerHTML = d.methods.map(m => `<option value="${m}">${m}</option>`).join('');
            const display = document.getElementById('cv-methods');
            if (display) display.innerHTML = d.methods.map(m =>
                `<span class="badge" style="margin:2px">${m}</span>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createStudy() {
        const title             = document.getElementById('cv-title').value.trim();
        const endpointsRaw      = document.getElementById('cv-endpoints').value.trim();
        const blinding          = document.getElementById('cv-blinding').value;
        const randomization     = document.getElementById('cv-randomization').value;
        const target_n          = parseInt(document.getElementById('cv-target-n').value, 10);
        if (!title || !endpointsRaw) { toast('Title and endpoints required', 'warn'); return; }
        const primary_endpoints = endpointsRaw.split(',').map(s => s.trim()).filter(Boolean);
        const arms = [
            { name: 'Treatment', intervention_type: 'active', target_n: Math.ceil(target_n / 2) },
            { name: 'Control', intervention_type: 'placebo', target_n: Math.floor(target_n / 2) }
        ];
        try {
            await api.post('/api/v1/clinicalvalidation/studies/create', { title, primary_endpoints, blinding, randomization, target_n, arms });
            toast('Study created', 'success');
            await this.loadStudies();
            await this.loadDashboard();
        } catch (e) { toast(e.message, 'error'); }
    }
};
