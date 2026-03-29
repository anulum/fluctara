window.sdkadminPanel = {
    async activate() { await this.loadOrganizations(); },
    deactivate() {},

    async loadOrganizations() {
        try {
            const d = await api.get('/api/v1/sdk/organizations');
            const el = document.getElementById('sdk-orgs');
            if (!d.organizations.length) { el.innerHTML = '<p class="text-muted">No organizations</p>'; return; }
            el.innerHTML = d.organizations.map(o => `<div class="card">
                <div class="flex-between"><h4>${o.name}</h4><span class="badge badge-blue">${o.type}</span></div>
                <div class="text-sm text-muted">${o.contact_email}</div>
                <div class="text-sm" style="margin-top:4px">
                    Licenses: <span class="mono">${o.license_count || 0}</span> &middot;
                    Clinicians: <span class="mono">${o.clinician_count || 0}</span>
                </div>
                <div id="sdk-licenses-${o.id}" style="margin-top:4px"></div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async registerOrg() {
        const name = document.getElementById('sdk-org-name').value.trim();
        const type = document.getElementById('sdk-org-type')?.value || 'clinic';
        const contact_email = document.getElementById('sdk-org-email')?.value.trim() || '';
        if (!name) { toast('Organization name required', 'warn'); return; }
        try {
            await api.post('/api/v1/sdk/organizations', { name, type, contact_email });
            toast('Organization registered', 'success');
            await this.loadOrganizations();
        } catch (e) { toast(e.message, 'error'); }
    },

    async issueLicense() {
        const organization_id = document.getElementById('sdk-org-id')?.value.trim();
        const tier = document.getElementById('sdk-tier').value;
        if (!organization_id) { toast('Organization ID required', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/sdk/licenses', { organization_id, tier });
            toast(`License issued: ${d.license_key || d.id}`, 'success');
            await this.loadOrganizations();
        } catch (e) { toast(e.message, 'error'); }
    }
};
