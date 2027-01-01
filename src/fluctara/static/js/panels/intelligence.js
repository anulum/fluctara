// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Session suggestions and insights

window.intelligencePanel = {
    async activate() { await this.loadRecommendations(); },
    deactivate() {},

    async loadRecommendations() {
        try {
            const d = await api.get('/api/v1/intelligence/recommend?limit=5');
            const recs = d.recommendations || d;
            const el = document.getElementById('intel-recs');
            replacePanelList(el, recs.map(r => {
                const row = panelNode('div', 'flex-between', panelNode('h3', '', r.protocol_id));
                if (r.confidence != null) row.append(panelBadge((r.confidence * 100).toFixed(0) + '%', 'blue'));
                return panelNode('div', 'card', row, panelNode('p', 'text-sm text-muted separated', r.reason));
            }), 'Complete some sessions to get recommendations');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInsights() {
        const sessionId = document.getElementById('intel-session-id').value.trim();
        if (!sessionId) { toast('Enter a session ID', 'warn'); return; }
        try {
            const d = await api.get(`/api/v1/intelligence/insights/${sessionId}`);
            const el = document.getElementById('intel-insights');
            const section = (title, items) => {
                const rows = (items || []).map(item => panelNode('li', 'text-sm', item));
                if (!rows.length) rows.push(panelNode('li', 'text-muted', 'None'));
                return panelNode('div', 'card', panelNode('h4', '', title), panelNode('ul', '', ...rows));
            };
            el.replaceChildren(section('Strengths', d.strengths),
                section('Improvements', d.improvements), section('Next Steps', d.next_steps));
        } catch (e) { toast(e.message, 'error'); }
    }
};
