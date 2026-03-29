window.enterprisePanel = {
    async activate() {
        await Promise.all([this.loadHIPAA(), this.loadEHRSystems()]);
    },
    deactivate() {},

    async loadHIPAA() {
        try {
            const d = await api.get('/api/v1/enterprise/hipaa/compliance-checklist');
            const el = document.getElementById('ent-hipaa');
            const categories = Object.entries(d).filter(([k]) => k !== 'detail');
            const total = categories.reduce((n, [, items]) => n + items.length, 0);
            el.innerHTML = `<div class="card"><div class="flex-between"><h4>HIPAA Compliance</h4>
                <span class="badge badge-blue">${total} items</span></div>
                ${categories.map(([cat, items]) => `
                    <div class="text-sm" style="margin-top:8px;font-weight:600;text-transform:capitalize">${cat}</div>
                    ${items.map(item => `<div class="text-sm text-muted" style="padding:2px 0 2px 12px;border-bottom:1px solid var(--border)">${item}</div>`).join('')}
                `).join('')}
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadEHRSystems() {
        try {
            const d = await api.get('/api/v1/enterprise/ehr/systems');
            const el = document.getElementById('ent-ehr');
            if (!d.systems?.length) { el.innerHTML = '<p class="text-muted">No EHR systems</p>'; return; }
            el.innerHTML = d.systems.map(s => `<div class="card">
                <div class="flex-between"><h4>${s.system}</h4><span class="badge">${s.fhir_version}</span></div>
                <div class="text-sm" style="margin-top:4px">${(s.capabilities || []).join(' &middot; ')}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createOrg() {
        const name = document.getElementById('ent-org-name').value.trim();
        const admin_email = document.getElementById('ent-admin-email').value.trim();
        const org_type = document.getElementById('ent-org-type').value;
        const hipaa_baa_signed = document.getElementById('ent-hipaa-baa')?.checked || false;
        if (!name || !admin_email) { toast('Name and admin email required', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/enterprise/organization', { name, org_type, admin_email, hipaa_baa_signed, seats: 10 });
            document.getElementById('ent-org-id').textContent = d.org_id || '--';
            toast('Organisation created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createProvider() {
        const org_id = document.getElementById('ent-org-id').textContent;
        const name = document.getElementById('ent-prov-name').value.trim();
        const email = document.getElementById('ent-prov-email').value.trim();
        const credentials = document.getElementById('ent-prov-creds').value.trim();
        if (!org_id || org_id === '--') { toast('Create an organisation first', 'warn'); return; }
        if (!name || !email) { toast('Provider name and email required', 'warn'); return; }
        try {
            await api.post('/api/v1/enterprise/provider', { org_id, name, email, credentials: credentials ? [credentials] : [] });
            toast('Provider added', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createTelehealth() {
        const provider_id = document.getElementById('ent-tele-provider').value.trim();
        const patient_id = document.getElementById('ent-tele-patient').value.trim();
        if (!provider_id || !patient_id) { toast('Provider and patient IDs required', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/enterprise/telehealth/session', { provider_id, patient_id });
            document.getElementById('ent-session-url').innerHTML = d.video_room_url
                ? `<a href="${d.video_room_url}" target="_blank" class="mono text-sm">${d.video_room_url}</a>`
                : `<span class="mono text-sm">${d.session_id}</span>`;
            toast('Telehealth session created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
