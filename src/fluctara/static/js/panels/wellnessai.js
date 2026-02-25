window.wellnessaiPanel = {
    async activate() {
        await Promise.all([this.loadDashboard(), this.loadPredictionTypes()]);
        await this.loadRiskTypes();
    },
    deactivate() {},

    async loadDashboard() {
        try {
            const d = await api.get('/api/v1/wellnessai/dashboard/demo_user');
            document.getElementById('wa-dashboard').innerHTML = `<div class="grid-3">
                <div><span class="text-sm text-muted">Wellness Score</span><div class="mono">${(d.wellness_score ?? 0).toFixed(1)}</div></div>
                <div><span class="text-sm text-muted">Trend</span><div class="mono">${d.trend ?? '--'}</div></div>
                <div><span class="text-sm text-muted">Risk Level</span>
                    <div><span class="badge ${d.risk_level === 'high' ? 'badge-red' : d.risk_level === 'medium' ? '' : 'badge-green'}">${d.risk_level ?? '--'}</span></div>
                </div>
            </div>
            ${d.top_recommendations ? `<div style="margin-top:var(--space-sm)">${d.top_recommendations.map(r =>
                `<div class="text-sm" style="padding:2px 0">&bull; ${r}</div>`).join('')}</div>` : ''}`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async recordData() {
        const metric = document.getElementById('wa-metric').value;
        const value  = parseFloat(document.getElementById('wa-value').value);
        if (isNaN(value)) { toast('Enter a numeric value', 'warn'); return; }
        try {
            await api.post('/api/v1/wellnessai/data/record', { user_id: 'demo_user', metric, value });
            toast(`${metric} recorded`, 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async getPredictions() {
        const sel = document.getElementById('wa-pred-type');
        const prediction_types = [sel.value];
        try {
            const d = await api.post('/api/v1/wellnessai/predict', { user_id: 'demo_user', prediction_types, features: {} });
            document.getElementById('wa-predictions').innerHTML = d.predictions.map(p =>
                `<div class="card">
                    <div class="flex-between">
                        <span class="text-sm">${p.type}</span>
                        <span class="badge badge-blue">${(p.confidence * 100).toFixed(0)}% conf</span>
                    </div>
                    <div class="mono">${typeof p.value === 'number' ? p.value.toFixed(2) : p.value}</div>
                    ${p.horizon ? `<div class="text-sm text-muted">${p.horizon}</div>` : ''}
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async getRisk() {
        const risk_type = document.getElementById('wa-risk-type').value;
        try {
            const d = await api.post('/api/v1/wellnessai/risk/assess', { user_id: 'demo_user', risk_type, indicators: {} });
            const color = d.level === 'high' ? 'var(--danger)' : d.level === 'medium' ? 'var(--warning)' : 'var(--success)';
            document.getElementById('wa-risk').innerHTML = `<div class="card" style="border-left:3px solid ${color}">
                <div class="flex-between"><span>${risk_type}</span>
                    <span class="badge" style="background:${color}">${d.level}</span></div>
                <div class="mono">${(d.score ?? 0).toFixed(2)}</div>
                ${d.factors ? `<div class="text-sm text-muted">${d.factors.join(', ')}</div>` : ''}
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async getRecommendations() {
        const goals = document.getElementById('wa-goals').value.split(',').map(s => s.trim()).filter(Boolean);
        try {
            const d = await api.post('/api/v1/wellnessai/recommendations', { user_id: 'demo_user', goals });
            document.getElementById('wa-recs').innerHTML = d.recommendations.map(r =>
                `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span class="text-sm">${r.action}</span>
                    <span class="badge ${r.priority === 'high' ? 'badge-red' : r.priority === 'medium' ? '' : 'badge-green'}">${r.priority}</span>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadPredictionTypes() {
        try {
            const d = await api.get('/api/v1/wellnessai/predict/types');
            const sel = document.getElementById('wa-pred-type');
            sel.innerHTML = d.types.map(t => `<option value="${t.id}">${t.name}</option>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadRiskTypes() {
        try {
            const d = await api.get('/api/v1/wellnessai/risk/types');
            const sel = document.getElementById('wa-risk-type');
            sel.innerHTML = d.types.map(t => `<option value="${t.id}">${t.name}</option>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async getDailyInsights() {
        try {
            const d = await api.post('/api/v1/wellnessai/insights/daily', { user_id: 'demo_user', features: {} });
            document.getElementById('wa-insights').innerHTML = d.insights.map(i =>
                `<div class="card" style="margin-bottom:var(--space-sm)">
                    <div class="flex-between"><span class="text-sm">${i.title}</span>
                        <span class="badge">${i.category}</span></div>
                    <div class="text-sm text-muted">${i.body}</div>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    }
};
