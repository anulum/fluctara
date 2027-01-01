// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Reference checklists, trial records and billing catalogue

window.clinicalcertPanel = {
    async activate() { await this.loadRoadmap(); },
    deactivate() {},

    async loadRoadmap() {
        try {
            const d = await api.get('/api/v1/clinicalcert/roadmap');
            const el = document.getElementById('cc-roadmap');
            const sections = (d.phases || []).map(phase => {
                const label = phase.name || phase.step;
                const activities = (phase.activities || []).map(text => panelNode('li', '', text));
                const card = panelNode('div', 'card', panelNode('h4', '', label),
                    panelNode('ul', 'text-sm', ...activities));
                if (phase.sources?.length) {
                    card.append(panelNode('p', 'text-sm text-muted spaced', phase.sources.join(' · ')));
                }
                return card;
            });
            el.replaceChildren(panelNode('h4', '', 'Certification Roadmap'),
                panelNode('p', 'text-sm message-card', d.regulatory_status), ...sections);
        } catch (e) { toast(e.message, 'error'); }
    },

    async load510k() {
        try {
            const d = await api.get('/api/v1/clinicalcert/regulatory/510k/checklist');
            const el = document.getElementById('cc-510k');
            const items = (d.checklist || []).map(item => panelNode('li', 'text-sm list-entry', item.item));
            el.replaceChildren(panelNode('div', 'card', panelNode('h4', '', '510(k) Checklist'),
                panelNode('ul', '', ...items)));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadCE() {
        try {
            const d = await api.get('/api/v1/clinicalcert/regulatory/ce/requirements');
            const el = document.getElementById('cc-ce');
            const rows = (d.requirements || []).map(r => panelNode('div', 'text-sm list-entry',
                panelNode('div', '', r.requirement), panelNode('div', 'text-muted', r.source)));
            el.replaceChildren(panelNode('div', 'card', panelNode('h4', '', 'CE Mark Requirements'), ...rows));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTrials() {
        try {
            const d = await api.get('/api/v1/clinicalcert/trials');
            const el = document.getElementById('cc-trials');
            replacePanelList(el, (d.trials || []).map(t => {
                const card = panelNode('div', 'card',
                    panelHeading(t.title, panelBadge('Phase ' + t.phase, 'blue')),
                    panelNode('div', 'text-sm', t.sponsor, ' · Enrolled: ', t.enrollment ?? '—'),
                    panelNode('div', 'text-sm separated', 'Status: ',
                        panelBadge(t.status, t.status === 'recruiting' ? 'green' : '')));
                if (t.principal_investigator) {
                    card.append(panelNode('div', 'text-sm', 'Investigator: ', t.principal_investigator));
                }
                if (t.sites?.length) card.append(panelNode('div', 'text-sm', 'Sites: ', t.sites.join(', ')));
                return card;
            }), 'No trials');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInsurance() {
        try {
            const d = await api.get('/api/v1/clinicalcert/insurance/codes');
            const el = document.getElementById('cc-insurance');
            const rows = (d.codes || []).map(c => panelNode('tr', '',
                panelNode('td', 'mono', c.code),
                panelNode('td', 'text-sm', c.description),
                panelNode('td', 'text-sm', c.category || '—')));
            el.replaceChildren(rows.length ? panelTable(['Code', 'Description', 'Category'], rows)
                : panelNode('p', 'text-muted', 'No billing codes'));
        } catch (e) { toast(e.message, 'error'); }
    }
};
