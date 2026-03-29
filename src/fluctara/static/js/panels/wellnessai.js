window.wellnessaiPanel = {
    async activate() {
        await Promise.all([this.loadDashboard(), this.loadPredictionTypes()]);
        await this.loadRiskTypes();
    },
    deactivate() {},

    async loadDashboard() {
        try {
            const d = await api.get('/api/v1/wellnessai/dashboard/demo_user');
            const metricList = (d.tracked_metrics ?? []).join(', ') || 'none';
            const latestEntries = Object.entries(d.latest_values ?? {});
            document.getElementById('wa-dashboard').innerHTML = `<div class="grid-3">
                <div><span class="text-sm text-muted">Data Points</span><div class="mono">${d.total_data_points ?? 0}</div></div>
                <div><span class="text-sm text-muted">Tracked Metrics</span><div class="mono text-sm">${metricList}</div></div>
                <div><span class="text-sm text-muted">Span (days)</span><div class="mono">${d.data_span_days ?? 0}</div></div>
            </div>
            ${latestEntries.length ? `<div style="margin-top:var(--space-sm)">${latestEntries.map(([k, v]) =>
                `<div class="text-sm" style="padding:2px 0">&bull; ${k}: <span class="mono">${v}</span></div>`).join('')}</div>` : ''}`;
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
        const types = [sel.value];
        try {
            const d = await api.post('/api/v1/wellnessai/predict', { user_id: 'demo_user', types, features: {} });
            document.getElementById('wa-predictions').innerHTML = d.predictions.map(p =>
                `<div class="card">
                    <div class="flex-between">
                        <span class="text-sm">${p.prediction_type}</span>
                        <span class="badge badge-blue">${(p.confidence * 100).toFixed(0)}% conf</span>
                    </div>
                    <div class="mono">${typeof p.predicted_value === 'number' ? p.predicted_value.toFixed(2) : p.predicted_value}</div>
                    ${p.timeframe ? `<div class="text-sm text-muted">${p.timeframe}</div>` : ''}
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async getRisk() {
        const sel = document.getElementById('wa-risk-type');
        const risk_type = sel ? sel.value : 'burnout';
        try {
            const d = await api.post('/api/v1/wellnessai/risk/assess', { user_id: 'demo_user', risk_type, indicators: {} });
            const color = d.risk_level === 'high' ? 'var(--danger)' : d.risk_level === 'moderate' ? 'var(--warning)' : 'var(--success)';
            document.getElementById('wa-risk').innerHTML = `<div class="card" style="border-left:3px solid ${color}">
                <div class="flex-between"><span>${risk_type}</span>
                    <span class="badge" style="background:${color}">${d.risk_level}</span></div>
                <div class="mono">${(d.risk_score ?? 0).toFixed(2)}</div>
                ${d.contributing_factors?.length ? `<div class="text-sm text-muted">${d.contributing_factors.map(f => f.indicator).join(', ')}</div>` : ''}
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async getRecommendations() {
        const goals = document.getElementById('wa-goals').value.split(',').map(s => s.trim()).filter(Boolean);
        try {
            const d = await api.post('/api/v1/wellnessai/recommendations', { user_id: 'demo_user', goals });
            document.getElementById('wa-recommendations').innerHTML = d.recommendations.map(r => {
                const pct = (r.priority * 100).toFixed(0);
                const cls = r.priority >= 0.6 ? 'badge-red' : r.priority >= 0.3 ? '' : 'badge-green';
                return `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span class="text-sm">${r.title}</span>
                    <span class="badge ${cls}">${pct}%</span>
                </div>`;
            }).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadPredictionTypes() {
        try {
            const d = await api.get('/api/v1/wellnessai/predict/types');
            const sel = document.getElementById('wa-pred-type');
            sel.innerHTML = d.types.map(t => `<option value="${t}">${t}</option>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadRiskTypes() {
        try {
            const d = await api.get('/api/v1/wellnessai/risk/types');
            const sel = document.getElementById('wa-risk-type');
            if (sel) sel.innerHTML = d.types.map(t => `<option value="${t}">${t}</option>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async getDailyInsights() {
        try {
            const d = await api.post('/api/v1/wellnessai/insights/daily', { user_id: 'demo_user', features: {} });
            document.getElementById('wa-insights').innerHTML = d.insights.map(text =>
                `<div class="card" style="margin-bottom:var(--space-sm)">
                    <div class="text-sm">${text}</div>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    }
};
