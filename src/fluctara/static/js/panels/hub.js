// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Integration partners and example code

window.hubPanel = {
    async activate() { await this.loadPartners(); await this.loadTemplates(); },
    deactivate() {},

    async loadPartners() {
        try {
            const d = await api.get('/api/v1/hub/partners');
            const el = document.getElementById('hub-partners');
            replacePanelList(el, d.partners.map(p => {
                const card = panelNode('div', 'card', panelHeading(p.name, panelBadge(p.tier, 'blue')),
                    panelNode('div', 'text-sm text-muted',
                        `Rate limit: ${p.rate_limit}/hr · Webhooks: ${p.webhooks.length}`));
                if (p.api_key_id) card.append(panelNode('div', 'mono text-sm separated', 'Key ID: ', p.api_key_id));
                return card;
            }), 'No partners registered');
        } catch (e) { toast(e.message, 'error'); }
    },

    async registerPartner() {
        const name = document.getElementById('hub-partner-name').value.trim();
        const tier = document.getElementById('hub-partner-tier').value;
        if (!name) { toast('Name required', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/hub/partners', { name, tier });
            toast(`Partner registered: ${d.name}`, 'success');
            await this.loadPartners();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTemplates() {
        try {
            const d = await api.get('/api/v1/hub/templates');
            const el = document.getElementById('hub-templates');
            el.replaceChildren(...d.templates.map(t => panelNode('div', 'card',
                panelHeading(t.name, panelBadge(t.category)),
                panelNode('p', 'text-sm text-muted', t.description),
                panelNode('code', 'text-sm mono separated', t.example_code))));
        } catch (e) { toast(e.message, 'error'); }
    }
};
