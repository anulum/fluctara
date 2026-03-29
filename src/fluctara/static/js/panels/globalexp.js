window.globalexpPanel = {
    async activate() { await Promise.all([this.loadRegions(), this.loadFrameworks()]); },
    deactivate() {},

    async loadRegions() {
        try {
            const d = await api.get('/api/v1/globalexp/regions');
            const el = document.getElementById('ge-regions');
            if (!d.regions.length) { el.innerHTML = '<p class="text-muted">No regions configured</p>'; return; }
            el.innerHTML = d.regions.map(r => `<div class="card">
                <div class="flex-between"><h4>${r.display_name}</h4><span class="badge badge-blue">${r.region}</span></div>
                <div class="text-sm text-muted">Timezone: ${r.timezone}</div>
                <div style="margin-top:4px">${(r.frameworks || []).map(f => `<span class="badge" style="margin:2px">${f}</span>`).join('')}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadFrameworks() {
        try {
            const d = await api.get('/api/v1/globalexp/frameworks');
            const el = document.getElementById('ge-frameworks');
            el.innerHTML = d.frameworks.map(f => `<div class="card">
                <div class="flex-between"><h4>${f.name}</h4><span class="badge">${f.jurisdiction}</span></div>
                <div class="text-sm text-muted">${(f.requirements || []).join(', ')}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async addPartner() {
        const region_id = document.getElementById('ge-region-id')?.value.trim();
        const name = document.getElementById('ge-partner-name')?.value.trim();
        const contact_email = document.getElementById('ge-partner-email')?.value.trim();
        if (!region_id || !name) { toast('Region and partner name required', 'warn'); return; }
        try {
            await api.post('/api/v1/globalexp/partners', { region_id, name, contact_email });
            toast('Partner added', 'success');
            const el = document.getElementById('ge-partners');
            if (el) await this.loadRegions();
        } catch (e) { toast(e.message, 'error'); }
    },

    async createDeployment() {
        const region_id = document.getElementById('ge-deploy-region')?.value.trim();
        const environment = document.getElementById('ge-deploy-env')?.value || 'staging';
        const endpoint_url = document.getElementById('ge-deploy-url')?.value.trim();
        if (!region_id || !endpoint_url) { toast('Region and endpoint URL required', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/globalexp/deployments', { region_id, environment, endpoint_url });
            const el = document.getElementById('ge-deployments');
            if (el) el.innerHTML += `<div class="card">
                <div class="flex-between"><h4>${d.id || 'Deployment'}</h4><span class="badge badge-green">${environment}</span></div>
                <div class="text-sm mono">${endpoint_url}</div>
            </div>`;
            toast('Deployment created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
