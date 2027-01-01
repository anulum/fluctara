// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Outcome and FHIR export controls

window.clinicalPanel = {
    async activate() { await this.refresh(); },
    deactivate() {},

    async refresh() {
        try {
            const [compliance, outcomes] = await Promise.all([
                api.get('/api/v1/clinical/compliance'),
                api.get('/api/v1/clinical/outcomes?limit=20'),
            ]);
            this._renderCompliance(compliance);
            this._renderOutcomes(outcomes.outcomes || outcomes);
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Render the signed-in account's summary without interpreting record labels as HTML. */
    _renderCompliance(summary) {
        const grades = Object.entries(summary.grade_distribution)
            .map(([grade, count]) => `${grade} · ${count}`);
        const distribution = panelNode('div', 'metric-card',
            panelNode('div', 'stat-label', 'Grade Distribution'),
            panelNode('div', 'text-sm mono', grades.join(' / ') || 'No grades'));
        document.getElementById('clin-compliance').replaceChildren(panelNode('div', 'grid-4',
            panelMetric('Sessions', summary.total_sessions),
            panelMetric('Avg Duration', `${summary.avg_duration.toFixed(0)}s`),
            panelMetric('Avg EVS', summary.avg_evs.toFixed(1)),
            distribution));
    },

    /** Bind each export to the full session identifier returned with the outcome. */
    _renderOutcomes(outcomes) {
        const el = document.getElementById('clin-outcomes');
        if (!outcomes.length) {
            replacePanelList(el, [], 'No outcomes recorded');
            return;
        }
        const rows = outcomes.map(o => {
            const download = panelButton('btn btn-sm btn-secondary', () => this.fhir(o.session_id), 'Export');
            download.setAttribute('aria-label', `Export FHIR for session ${o.session_id}`);
            return panelNode('tr', '',
                panelNode('td', 'mono text-sm', o.session_id.slice(0, 8)),
                panelNode('td', '', o.protocol_id || '--'),
                panelNode('td', '', panelNode('span', 'badge badge-blue', o.evs_grade)),
                panelNode('td', 'mono', o.evs_avg.toFixed(1)),
                panelNode('td', 'mono', `${o.duration_s.toFixed(0)}s`),
                panelNode('td', '', download));
        });
        el.replaceChildren(panelTable(['Session', 'Protocol', 'Grade', 'EVS Avg', 'Duration', 'FHIR'], rows));
    },

    async fhir(sessionId) {
        try {
            const d = await api.get(`/api/v1/clinical/fhir/${encodeURIComponent(sessionId)}`);
            const blob = new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url; a.download = `fhir_${sessionId}.json`; a.click();
            URL.revokeObjectURL(url);
            toast('FHIR exported', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
