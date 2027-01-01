// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Organisation checklists and video rooms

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
            const card = panelNode('div', 'card',
                panelHeading('HIPAA Compliance', panelBadge(total + ' items', 'blue')));
            for (const [category, items] of categories) {
                card.append(panelNode('div', 'text-sm category', category),
                    ...items.map(item => panelNode('div', 'text-sm text-muted list-entry', item)));
            }
            el.replaceChildren(card);
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadEHRSystems() {
        try {
            const d = await api.get('/api/v1/enterprise/ehr/systems');
            const el = document.getElementById('ent-ehr');
            replacePanelList(el, (d.systems || []).map(system => panelNode('div', 'card',
                panelHeading(system.system, panelBadge(system.fhir_version)),
                panelNode('div', 'text-sm separated', (system.capabilities || []).join(' · ')))),
                'No EHR systems');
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
            const room = d.video_room_url;
            const target = document.getElementById('ent-session-url');
            let address;
            try {
                if (room) address = new URL(room);
            } catch {
                // A session ID remains useful when the service has no usable room address.
            }
            if (address?.protocol === 'https:') {
                const link = panelNode('a', 'mono text-sm', room);
                link.href = address.href;
                link.target = '_blank';
                link.rel = 'noopener noreferrer';
                target.replaceChildren(link);
            } else {
                target.replaceChildren(panelNode('span', 'mono text-sm', d.session_id));
            }
            toast('Telehealth session created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
