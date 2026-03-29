window.multitenantPanel = {
    async activate() { await this.loadTenants(); },
    deactivate() {},

    async loadTenants() {
        try {
            const d = await api.get('/api/v1/tenants/');
            const el = document.getElementById('mt-tenants');
            if (!d.tenants.length) { el.innerHTML = '<p class="text-muted">No tenants</p>'; return; }
            el.innerHTML = d.tenants.map(t => `<div class="card" onclick="multitenantPanel.selectTenant('${t.tenant_id}')" style="cursor:pointer">
                <div class="flex-between"><h4>${t.name}</h4><span class="badge badge-blue">${t.plan}</span></div>
                <div class="text-sm text-muted">Slug: ${t.slug} &middot; Max members: ${t.max_members}</div>
                ${t.custom_domain ? `<div class="text-sm mono">${t.custom_domain}</div>` : ''}
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createTenant() {
        const name = document.getElementById('mt-name').value.trim();
        const slug = document.getElementById('mt-slug').value.trim();
        const plan = document.getElementById('mt-plan').value;
        if (!name || !slug) { toast('Name and slug required', 'warn'); return; }
        try {
            await api.post('/api/v1/tenants/', { name, slug, plan });
            toast('Tenant created', 'success');
            await this.loadTenants();
        } catch (e) { toast(e.message, 'error'); }
    },

    async selectTenant(tid) {
        try {
            const [t, members, audit] = await Promise.all([
                api.get(`/api/v1/tenants/${tid}`),
                api.get(`/api/v1/tenants/${tid}/members`),
                api.get(`/api/v1/tenants/${tid}/audit?limit=10`),
            ]);
            document.getElementById('mt-detail').innerHTML = `
                <div class="card"><h3>${t.name}</h3>
                    <div class="grid-3" style="margin-top:var(--space-sm)">
                        <div><span class="text-sm text-muted">Plan:</span> <span class="badge badge-blue">${t.plan}</span></div>
                        <div><span class="text-sm text-muted">Members:</span> ${members.members.length}/${t.max_members}</div>
                        <div><span class="text-sm text-muted">Active:</span> <span class="badge ${t.active ? 'badge-green' : 'badge-red'}">${t.active ? 'Yes' : 'No'}</span></div>
                    </div>
                </div>
                <div class="card"><h4>Members</h4>
                    ${members.members.length ? members.members.map(m => `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                        <span class="mono text-sm">${m.user_id}</span><span class="badge">${m.role}</span>
                    </div>`).join('') : '<p class="text-muted">No members</p>'}
                </div>
                <div class="card"><h4>Audit Log</h4>
                    ${audit.entries.length ? audit.entries.map(e => `<div class="text-sm" style="padding:2px 0;border-bottom:1px solid var(--border)">
                        <span class="mono">${e.action}</span> on <span class="text-muted">${e.resource}</span> by ${e.actor}
                    </div>`).join('') : '<p class="text-muted">No entries</p>'}
                </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
