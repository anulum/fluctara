// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Study directory and shared templates

window.researchPanel = {
    async activate() { await Promise.all([this.loadStudies(), this.loadTemplates()]); },
    deactivate() {},

    async loadStudies() {
        try {
            const d = await api.get('/api/v1/research/studies');
            const el = document.getElementById('res-studies');
            replacePanelList(el, d.studies.map(study => {
                const status = panelBadge(study.status, study.status === 'active' ? 'green' : 'blue');
                const card = panelNode('div', 'card', panelHeading(study.title, status),
                    panelNode('div', 'text-sm text-muted', 'PI: ', study.pi || study.pi_id || '—',
                        ' · Institution: ', study.institution || study.institution_id || '—'));
                if (study.participant_count != null) {
                    card.append(panelNode('div', 'text-sm separated', 'Participants: ', study.participant_count));
                }
                if (study.target_enrollment != null) {
                    card.append(panelNode('div', 'text-sm separated', 'Target: ', study.target_enrollment));
                }
                if (study.protocol_type) card.append(panelNode('div', 'text-sm', 'Protocol: ', study.protocol_type));
                if (study.template_id) card.append(panelNode('div', 'text-sm', 'Template: ', study.template_id));
                return card;
            }), 'No studies');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTemplates() {
        try {
            const d = await api.get('/api/v1/research/templates');
            const el = document.getElementById('res-templates');
            el.replaceChildren(...d.templates.map(t => panelNode('div', 'card',
                panelHeading(t.name, panelBadge(t.study_type)),
                panelNode('p', 'text-sm text-muted', t.description))));
        } catch (e) { toast(e.message, 'error'); }
    },

    async createStudy() {
        const title = document.getElementById('res-title').value.trim();
        const pi = document.getElementById('res-pi').value.trim();
        const institution = document.getElementById('res-institution')?.value.trim() || '';
        const protocol_type = document.getElementById('res-protocol')?.value || 'observational';
        if (!title || !pi) { toast('Title and PI required', 'warn'); return; }
        try {
            await api.post('/api/v1/research/studies', { title, pi, institution, protocol_type });
            toast('Study created', 'success');
            await this.loadStudies();
        } catch (e) { toast(e.message, 'error'); }
    }
};
