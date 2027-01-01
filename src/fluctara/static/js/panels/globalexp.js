// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Regional frameworks and deployment information

window.globalexpPanel = {
    async activate() { await Promise.all([this.loadRegions(), this.loadFrameworks()]); },
    deactivate() {},

    async loadRegions() {
        try {
            const d = await api.get('/api/v1/globalexp/regions');
            const el = document.getElementById('ge-regions');
            replacePanelList(el, d.regions.map(r => panelNode('div', 'card',
                panelHeading(r.display_name, panelBadge(r.region, 'blue')),
                panelNode('div', 'text-sm text-muted', 'Timezone: ', r.timezone),
                panelNode('div', 'status-list separated', ...(r.frameworks || []).map(f => panelBadge(f))))),
                'No regions configured');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadFrameworks() {
        try {
            const d = await api.get('/api/v1/globalexp/frameworks');
            const el = document.getElementById('ge-frameworks');
            el.replaceChildren(...d.frameworks.map(f => panelNode('div', 'card',
                panelHeading(f.name, panelBadge(f.jurisdiction)),
                panelNode('div', 'text-sm text-muted', (f.requirements || []).join(', ')))));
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
            if (el) el.append(panelNode('div', 'card',
                panelHeading(d.id || 'Deployment', panelBadge(environment, 'green')),
                panelNode('div', 'text-sm mono', endpoint_url)));
            toast('Deployment created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
