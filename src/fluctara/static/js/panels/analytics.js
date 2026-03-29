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
            document.getElementById('ana-streak').textContent = `${m.streak_days || 0}d`;
            document.getElementById('ana-improvement').textContent = m.improvement_rate != null ? m.improvement_rate.toFixed(1) : '--';
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTrends() {
        const uid = this._userId();
        try {
            const t = await api.get(`/api/v1/analytics/trends/${uid}`);
            const el = document.getElementById('ana-trends');
            const arrow = t.direction === 'up' ? '&#9650;' : t.direction === 'down' ? '&#9660;' : '&#9654;';
            const color = t.direction === 'up' ? 'var(--success)' : t.direction === 'down' ? 'var(--danger)' : 'var(--text-muted)';
            el.innerHTML = `<span style="color:${color}">${arrow} ${t.change_pct}%</span> <span class="text-sm text-muted">(${t.metric})</span>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadGoals() {
        const uid = this._userId();
        try {
            const d = await api.get(`/api/v1/analytics/goals/${uid}`);
            const el = document.getElementById('ana-goals');
            if (!d.goals.length) { el.innerHTML = '<p class="text-muted">No goals set</p>'; return; }
            el.innerHTML = d.goals.map(g => `<div class="card" style="border-left:3px solid ${g.achieved ? 'var(--success)' : 'var(--accent-cyan)'}">
                <div class="flex-between"><h4>${g.goal_type}</h4><span class="badge ${g.achieved ? 'badge-green' : 'badge-blue'}">${g.achieved ? 'Done' : `${g.current_value}/${g.target_value}`}</span></div>
                <div class="progress-bar" style="margin-top:4px"><div class="fill" style="width:${Math.min(100, (g.current_value / g.target_value) * 100)}%"></div></div>
            </div>`).join('');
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
            if (!d.insights.length) { el.innerHTML = '<p class="text-muted">No insights yet</p>'; return; }
            el.innerHTML = d.insights.map(i => `<div class="card" style="border-left:3px solid ${i.priority === 'high' ? 'var(--danger)' : 'var(--accent-cyan)'}">
                <div class="flex-between"><span class="badge badge-blue">${i.insight_type}</span><span class="text-sm text-muted">${i.priority}</span></div>
                <h4 style="margin-top:4px">${i.title}</h4>
                <p class="text-sm text-muted">${i.description}</p>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    }
};
