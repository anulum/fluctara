window.predictivePanel = {
    async activate() { await this.loadPopulation(); },
    deactivate() {},

    async loadPopulation() {
        try {
            const d = await api.get('/api/v1/predictive/population');
            const el = document.getElementById('pred-population');
            el.innerHTML = `<div class="card">
                <h4>Population Summary</h4>
                <div class="grid-3" style="margin-top:var(--space-sm)">
                    <div><span class="text-sm text-muted">Total Users</span><div class="mono">${d.total_users || 0}</div></div>
                    <div><span class="text-sm text-muted">Avg Score</span><div class="mono">${(d.avg_health_score || 0).toFixed(1)}</div></div>
                    <div><span class="text-sm text-muted">At Risk</span><div class="mono" style="color:var(--danger)">${d.at_risk_count || 0}</div></div>
                </div>
                ${d.risk_distribution ? `<div style="margin-top:var(--space-sm)">
                    ${Object.entries(d.risk_distribution).map(([k, v]) => `<div class="flex-between text-sm" style="padding:2px 0">
                        <span>${k}</span><span class="mono">${v}</span>
                    </div>`).join('')}
                </div>` : ''}
                ${d.trend_summary ? `<div class="text-sm text-muted" style="margin-top:4px">${d.trend_summary}</div>` : ''}
            </div>`;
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
            const color = d.risk_level === 'high' ? 'var(--danger)' : d.risk_level === 'medium' ? 'var(--warning)' : 'var(--success)';
            el.innerHTML = `<div class="card" style="border-left:3px solid ${color}">
                <div class="flex-between"><h4>${user_id}</h4><span class="badge" style="background:${color}">${d.risk_level}</span></div>
                <div class="mono">${(d.risk_score || 0).toFixed(2)}</div>
                ${d.factors ? `<div class="text-sm text-muted" style="margin-top:4px">${d.factors.join(', ')}</div>` : ''}
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
