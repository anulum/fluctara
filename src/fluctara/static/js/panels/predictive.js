// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Population summaries and recorded trends

window.predictivePanel = {
    async activate() { await this.loadPopulation(); },
    deactivate() {},

    async loadPopulation() {
        try {
            const d = await api.get('/api/v1/predictive/population');
            const el = document.getElementById('pred-population');
            const card = panelNode('div', 'card', panelNode('h4', '', 'Population Summary'),
                panelNode('div', 'grid-3 spaced',
                    panelSummary('Total Users', d.total_users || 0),
                    panelSummary('Avg Score', (d.avg_health_score || 0).toFixed(1)),
                    panelSummary('At Risk', d.at_risk_count || 0)));
            if (d.risk_distribution) {
                const rows = Object.entries(d.risk_distribution).map(([label, count]) =>
                    panelNode('div', 'flex-between text-sm',
                        panelNode('span', '', label), panelNode('span', 'mono', count)));
                card.append(panelNode('div', 'spaced', ...rows));
            }
            if (d.trend_summary) card.append(panelNode('div', 'text-sm text-muted separated', d.trend_summary));
            el.replaceChildren(card);
        } catch (e) { toast(e.message, 'error'); }
    },

    async recordMetric() {
        const user_id = document.getElementById('pred-user').value.trim();
        const category = document.getElementById('pred-category').value.trim();
        const value = parseFloat(document.getElementById('pred-value').value);
        if (!user_id || !category || isNaN(value)) { toast('User, category, and value required', 'warn'); return; }
        try {
            await api.post('/api/v1/predictive/metrics', { user_id, category, value });
            toast('Metric recorded', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async assessRisk() {
        const user_id = document.getElementById('pred-user').value.trim();
        if (!user_id) { toast('User ID required', 'warn'); return; }
        try {
            const d = await api.post(`/api/v1/predictive/risk/${user_id}`, {});
            const el = document.getElementById('pred-risk');
            const colour = d.risk_level === 'high' ? 'red' : d.risk_level === 'medium' ? 'amber' : 'green';
            const card = panelNode('div', 'card', panelHeading(user_id, panelBadge(d.risk_level, colour)),
                panelNode('div', 'mono', (d.risk_score || 0).toFixed(2)));
            card.style.borderLeft = `3px solid var(--accent-${colour})`;
            if (d.factors) card.append(panelNode('div', 'text-sm text-muted separated', d.factors.join(', ')));
            el.replaceChildren(card);
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTrends() {
        const user_id = document.getElementById('pred-user').value.trim();
        if (!user_id) { toast('User ID required', 'warn'); return; }
        try {
            const d = await api.get(`/api/v1/predictive/trends/${user_id}`);
            const el = document.getElementById('pred-trends');
            const trends = d.trends || d.categories || {};
            replacePanelList(el, Object.entries(trends).map(([category, trend]) => {
                const up = trend.direction === 'improving';
                const down = trend.direction === 'declining';
                const arrow = up ? '↑' : down ? '↓' : '→';
                const value = panelNode('span', 'mono', arrow, ' ', (trend.slope || 0).toFixed(3));
                value.style.color = up ? 'var(--accent-green)' : down ? 'var(--accent-red)' : 'var(--text-muted)';
                return panelNode('div', 'flex-between text-sm list-entry', panelNode('span', '', category), value);
            }), 'No trend data');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadForecast() {
        const user_id = document.getElementById('pred-user').value.trim();
        if (!user_id) { toast('User ID required', 'warn'); return; }
        try {
            const d = await api.get(`/api/v1/predictive/forecast/${user_id}`);
            const el = document.getElementById('pred-forecast');
            const forecasts = d.forecasts || [];
            replacePanelList(el, forecasts.map(f => {
                const card = panelNode('div', 'card compact',
                    panelNode('div', 'flex-between', panelNode('strong', 'text-sm', f.metric || f.category),
                        panelNode('span', 'mono text-sm', (f.predicted_value ?? 0).toFixed(1))));
                if (f.confidence != null) {
                    card.append(panelNode('div', 'text-sm text-muted', 'Confidence: ', (f.confidence * 100).toFixed(0), '%'));
                }
                return card;
            }), 'No forecast data');
        } catch (e) { toast(e.message, 'error'); }
    }
};
