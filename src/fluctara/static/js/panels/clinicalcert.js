window.clinicalcertPanel = {
    async activate() { await this.loadRoadmap(); },
    deactivate() {},

    async loadRoadmap() {
        try {
            const d = await api.get('/api/v1/clinicalcert/roadmap');
            const el = document.getElementById('cc-roadmap');
            el.innerHTML = (d.phases || []).map(p => `<div class="card">
                <div class="flex-between">
                    <h4>Phase ${p.phase}: ${p.name}</h4>
                    <span class="badge badge-blue">$${(p.estimated_cost_usd || 0).toLocaleString()}</span>
                </div>
                <ul class="text-sm text-muted" style="margin:4px 0 0 16px">${(p.activities || []).map(a => `<li>${a}</li>`).join('')}</ul>
                <div class="text-sm" style="margin-top:4px">Duration: <span class="mono">${p.duration_months} months</span></div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async load510k() {
        try {
            const d = await api.get('/api/v1/clinicalcert/regulatory/510k/checklist');
            const el = document.getElementById('cc-510k');
            el.innerHTML = `<div class="card"><h4>510(k) Checklist</h4>
                ${(d.checklist || []).map(item => `<div class="flex-between text-sm" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span>${item.item}</span>
                    <span class="badge ${item.status === 'pending' ? '' : 'badge-green'}">${item.required ? 'Required' : 'Optional'}</span>
                </div>`).join('')}
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadCE() {
        try {
            const d = await api.get('/api/v1/clinicalcert/regulatory/ce/requirements');
            const el = document.getElementById('cc-ce');
            el.innerHTML = `<div class="card"><h4>CE Mark Requirements</h4>
                ${(d.requirements || []).map(r => `<div class="text-sm" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <div class="flex-between"><span>${r.requirement}</span></div>
                    <div class="text-muted" style="margin-top:2px">${r.regulation}</div>
                </div>`).join('')}
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTrials() {
        try {
            const d = await api.get('/api/v1/clinicalcert/trials');
            const el = document.getElementById('cc-trials');
            if (!d.trials?.length) { el.innerHTML = '<p class="text-muted">No trials</p>'; return; }
            el.innerHTML = d.trials.map(t => `<div class="card">
                <div class="flex-between"><h4>${t.title}</h4><span class="badge badge-blue">${t.phase}</span></div>
                <div class="text-sm text-muted">${t.sponsor} &middot; n=${t.target_enrollment ?? '--'}</div>
                <div class="text-sm" style="margin-top:4px">Status: <span class="badge ${t.status === 'recruiting' ? 'badge-green' : ''}">${t.status}</span></div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInsurance() {
        try {
            const d = await api.get('/api/v1/clinicalcert/insurance/codes');
            const el = document.getElementById('cc-insurance');
            el.innerHTML = `<div class="card"><h4>Billing Codes</h4>
                <table><thead><tr><th>Code</th><th>Description</th><th>Rate</th></tr></thead><tbody>
                ${(d.codes || []).map(c => `<tr>
                    <td class="mono">${c.code}</td>
                    <td class="text-sm">${c.description}</td>
                    <td class="mono">$${c.rate ?? '--'}</td>
                </tr>`).join('')}
                </tbody></table>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
