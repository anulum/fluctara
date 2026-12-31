// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Tenant membership and audit views

window.multitenantPanel = {
    async activate() {
        document.getElementById('mt-detail').replaceChildren();
        await this.loadTenants();
    },
    deactivate() {},

    /** Bind each tenant choice to its own identifier. */
    async loadTenants() {
        try {
            const d = await api.get('/api/v1/tenants/');
            const el = document.getElementById('mt-tenants');
            if (!d.tenants.length) { el.innerHTML = '<p class="text-muted">No tenants</p>'; return; }
            el.replaceChildren(...d.tenants.map(t => {
                const button = panelButton('card panel-choice', () => this.selectTenant(t.tenant_id),
                    panelNode('span', 'choice-title', t.name),
                    panelNode('span', 'mono text-sm', t.tenant_id));
                if (t.plan) button.append(panelNode('span', 'badge badge-blue', t.plan));
                if (t.slug) button.append(panelNode('span', 'text-sm', `Slug: ${t.slug}`));
                if (t.max_members) button.append(panelNode('span', 'text-sm', `Max members: ${t.max_members}`));
                if (t.custom_domain) button.append(panelNode('span', 'text-sm mono', t.custom_domain));
                return button;
            }));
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

    /** Late reads update only their own view, which a later choice has already detached. */
    async selectTenant(tid) {
        const view = panelNode('div', '', 'Loading organisation…');
        document.getElementById('mt-detail').replaceChildren(view);
        try {
            const [t, members, audit] = await Promise.all([
                api.get(`/api/v1/tenants/${tid}`),
                api.get(`/api/v1/tenants/${tid}/members`),
                api.get(`/api/v1/tenants/${tid}/audit?limit=10`),
            ]);
            const summary = panelNode('div', 'card',
                panelNode('h3', '', t.name), panelNode('div', 'mono text-sm', t.tenant_id));
            if (t.plan) summary.append(panelNode('div', 'text-sm', `Plan: ${t.plan}`));
            if (typeof t.active === 'boolean') {
                summary.append(panelNode('span', 'badge', t.active ? 'Active' : 'Inactive'));
            }
            const people = panelNode('div', 'card', panelNode('h4', '', `Members (${members.members.length})`));
            for (const person of members.members) {
                people.append(panelNode('div', 'flex-between',
                    panelNode('span', 'mono text-sm', person.user_id),
                    panelNode('span', 'badge', person.role)));
            }
            if (!members.members.length) people.append(panelNode('p', 'text-muted', 'No members'));
            const log = panelNode('div', 'card', panelNode('h4', '', 'Audit Log'));
            for (const entry of audit.entries) {
                log.append(panelNode('div', 'text-sm', `${entry.action} on ${entry.resource} by ${entry.actor}`));
            }
            if (!audit.entries.length) log.append(panelNode('p', 'text-muted', 'No entries'));
            view.replaceChildren(summary, people, log);
        } catch {
            view.textContent = 'Could not load the selected organisation.';
        }
    }
};
