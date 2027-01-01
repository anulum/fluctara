// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Study summaries, instruments and endpoints

window.clinicalvalidationPanel = {
    async activate() {
        await Promise.all([this.loadDashboard(), this.loadStudies()]);
        await Promise.all([this.loadInstruments(), this.loadRandomizationMethods()]);
    },
    deactivate() {},

    async loadDashboard() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/dashboard/overview');
            const phases = Object.entries(d.studies_by_phase || {}).map(([k, v]) => `${k}: ${v}`).join(', ');
            const overview = document.getElementById('cv-dashboard');
            overview.replaceChildren(
                panelSummary('Total Studies', d.total_studies ?? 0),
                panelSummary('Participants', d.total_participants ?? 0),
                panelSummary('Adverse Events', d.total_aes ?? 0));
            if (phases) overview.append(panelNode('div', 'text-sm text-muted spaced', 'By phase: ', phases));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadStudies() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/studies');
            document.getElementById('cv-studies').replaceChildren(...d.studies.map(study => {
                const phase = study.phase || study.status;
                const colour = ['recruitment', 'completed'].includes(phase) ? 'blue'
                    : ['intervention', 'analysis'].includes(phase) ? 'green' : '';
                const details = [];
                if (study.arm_count != null) details.push('Arms: ' + study.arm_count);
                if (study.target_n != null) details.push('N=' + study.target_n);
                if (study.blinding) details.push(study.blinding);
                if (study.randomization) details.push(study.randomization);
                const card = panelNode('div', 'card',
                    panelHeading(study.title, panelBadge(phase, colour)),
                    panelNode('div', 'text-sm text-muted', details.join(' · ')));
                const endpoints = study.primary_endpoints;
                if (endpoints?.length) {
                    card.append(panelNode('div', 'text-sm', Array.isArray(endpoints) ? endpoints.join(', ') : endpoints));
                }
                return card;
            }));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInstruments() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/instruments');
            document.getElementById('cv-instruments').replaceChildren(...d.instruments.map(i =>
                panelNode('div', 'flex-between text-sm list-entry', panelNode('span', '', i.name),
                    panelBadge(i.domain))));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadRandomizationMethods() {
        try {
            const d = await api.get('/api/v1/clinicalvalidation/randomization/methods');
            const sel = document.getElementById('cv-randomization');
            if (sel) sel.replaceChildren(...d.methods.map(m => new Option(m, m)));
            const display = document.getElementById('cv-methods');
            if (display) {
                display.classList.add('status-list');
                display.replaceChildren(...d.methods.map(m => panelBadge(m)));
            }
        } catch (e) { toast(e.message, 'error'); }
    },

    async createStudy() {
        const title             = document.getElementById('cv-title').value.trim();
        const endpointsRaw      = document.getElementById('cv-endpoints').value.trim();
        const blinding          = document.getElementById('cv-blinding').value;
        const randomization     = document.getElementById('cv-randomization').value;
        const target_n          = parseInt(document.getElementById('cv-target-n').value, 10);
        if (!title || !endpointsRaw) { toast('Title and endpoints required', 'warn'); return; }
        const primary_endpoints = endpointsRaw.split(',').map(s => s.trim()).filter(Boolean);
        const arms = [
            { name: 'Treatment', intervention_type: 'active', target_n: Math.ceil(target_n / 2) },
            { name: 'Control', intervention_type: 'placebo', target_n: Math.floor(target_n / 2) }
        ];
        try {
            await api.post('/api/v1/clinicalvalidation/studies/create', { title, primary_endpoints, blinding, randomization, target_n, arms });
            toast('Study created', 'success');
            await this.loadStudies();
            await this.loadDashboard();
        } catch (e) { toast(e.message, 'error'); }
    }
};
