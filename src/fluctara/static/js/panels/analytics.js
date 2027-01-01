// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Account trends, goals and insights

window.analyticsPanel = {
    async activate() { await this.loadMetrics(); },
    deactivate() {},

    _userId() { return document.getElementById('ana-user-id').value || 'default'; },

    async loadMetrics() {
        const uid = this._userId();
        const range = document.getElementById('ana-range').value || 'month';
        try {
            const m = await api.get(`/api/v1/analytics/metrics/${uid}?time_range=${range}`);
            document.getElementById('ana-total').textContent = m.total_sessions;
            document.getElementById('ana-completed').textContent = m.completed_sessions;
            document.getElementById('ana-duration').textContent = `${m.avg_duration_min || 0}m`;
            document.getElementById('ana-completion').textContent = `${((m.completion_rate || 0) * 100).toFixed(0)}%`;
            document.getElementById('ana-streak').textContent = m.streak_days == null ? '--' : m.streak_days + 'd';
            document.getElementById('ana-improvement').textContent = m.improvement_rate != null ? m.improvement_rate.toFixed(1) : '--';
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTrends() {
        const uid = this._userId();
        try {
            const t = await api.get(`/api/v1/analytics/trends/${uid}`);
            const el = document.getElementById('ana-trends');
            const up = t.direction === 'improving' || t.direction === 'up';
            const down = t.direction === 'declining' || t.direction === 'down';
            const arrow = up ? '▲' : down ? '▼' : '▶';
            const label = t.data_points < 2 ? 'Not enough data' : arrow + ' ' + t.direction;
            const change = panelNode('span', '', label);
            if (t.change_pct != null) change.append(' ', t.change_pct, '%');
            if (t.data_points >= 2 && up) change.style.color = 'var(--accent-green)';
            if (t.data_points >= 2 && down) change.style.color = 'var(--accent-red)';
            const count = t.data_points == null ? '' : ' · ' + t.data_points + ' observations';
            el.replaceChildren(change, ' ', panelNode('span', 'text-sm text-muted', t.metric, count));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadGoals() {
        const uid = this._userId();
        try {
            const d = await api.get(`/api/v1/analytics/goals/${uid}`);
            const el = document.getElementById('ana-goals');
            replacePanelList(el, d.goals.map(goal => {
                const label = goal.achieved ? 'Done' : `${goal.current_value}/${goal.target_value}`;
                const bar = panelProgress(goal.current_value / goal.target_value * 100);
                bar.classList.add('separated');
                const card = panelNode('div', 'card',
                    panelHeading(goal.goal_type, panelBadge(label, goal.achieved ? 'green' : 'blue')), bar);
                card.style.borderLeft = goal.achieved ? '3px solid var(--accent-green)' : '3px solid var(--accent-cyan)';
                return card;
            }), 'No goals set');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createGoal() {
        const uid = this._userId();
        const type = document.getElementById('ana-goal-type').value;
        const target = parseFloat(document.getElementById('ana-goal-target').value) || 10;
        try {
            await api.post('/api/v1/analytics/goals', { user_id: uid, goal_type: type, target_value: target });
            toast('Goal created', 'success');
            await this.loadGoals();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInsights() {
        const uid = this._userId();
        try {
            const d = await api.get(`/api/v1/analytics/insights/${uid}`);
            const el = document.getElementById('ana-insights');
            replacePanelList(el, d.insights.map(insight => {
                const card = panelNode('div', 'card',
                    panelNode('div', 'flex-between', panelBadge(insight.insight_type, 'blue'),
                        panelNode('span', 'text-sm text-muted', insight.priority)),
                    panelNode('h4', 'separated', insight.title),
                    panelNode('p', 'text-sm text-muted', insight.description));
                card.style.borderLeft = insight.priority === 'high'
                    ? '3px solid var(--accent-red)' : '3px solid var(--accent-cyan)';
                return card;
            }), 'No insights yet');
        } catch (e) { toast(e.message, 'error'); }
    }
};
