// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Data sharing agreements and study activity

window.researchcollabPanel = {
    async activate() { await Promise.all([this.loadDSAs(), this.loadActivity()]); },
    deactivate() {},

    async loadDSAs() {
        try {
            const d = await api.get('/api/v1/researchcollab/dsa');
            const el = document.getElementById('rc-dsas');
            replacePanelList(el, d.dsas.map(a => {
                const colour = a.status === 'active' ? 'green' : a.status === 'draft' ? 'blue' : 'red';
                return panelNode('div', 'card', panelHeading(a.title, panelBadge(a.status, colour)),
                    panelNode('div', 'text-sm text-muted', 'Study: ', a.study_id, ' · Parties: ',
                        (a.parties || []).join(', ')),
                    panelNode('div', 'text-sm mono separated', a.purpose || ''));
            }), 'No data sharing agreements');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadActivity() {
        try {
            const d = await api.get('/api/v1/researchcollab/activity');
            const el = document.getElementById('rc-activity');
            replacePanelList(el, d.activity.map(a => panelNode('div', 'text-sm list-entry',
                panelBadge(a.activity_type), ' ', panelNode('span', 'mono', a.actor), ' — ', a.summary)),
                'No recent activity');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createDSA() {
        const study_id = document.getElementById('rc-study').value.trim();
        const title = document.getElementById('rc-provider').value.trim();
        const recipient = document.getElementById('rc-recipient').value.trim();
        const purpose = document.getElementById('rc-terms')?.value.trim() || '';
        if (!study_id || !title || !recipient) { toast('Study, title, and party required', 'warn'); return; }
        try {
            await api.post('/api/v1/researchcollab/dsa', { study_id, title, parties: [title, recipient], purpose });
            toast('DSA created', 'success');
            await this.loadDSAs();
        } catch (e) { toast(e.message, 'error'); }
    }
};
