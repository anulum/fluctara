window.intelligencePanel = {
    async activate() { await this.loadRecommendations(); },
    deactivate() {},

    async loadRecommendations() {
        try {
            const d = await api.get('/api/v1/intelligence/recommend?limit=5');
            const recs = d.recommendations || d;
            const el = document.getElementById('intel-recs');
            if (!recs.length) { el.innerHTML = '<p class="text-muted">Complete some sessions to get recommendations</p>'; return; }
            el.innerHTML = recs.map(r => `
                <div class="card" style="border-left:3px solid var(--accent-cyan)">
                    <div class="flex-between">
                        <h3>${r.protocol_id}</h3>
                        <span class="badge badge-blue">${(r.confidence * 100).toFixed(0)}%</span>
                    </div>
                    <p class="text-sm text-muted" style="margin-top:4px">${r.reason}</p>
                </div>
            `).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadInsights() {
        const sessionId = document.getElementById('intel-session-id').value.trim();
        if (!sessionId) { toast('Enter a session ID', 'warn'); return; }
        try {
            const d = await api.get(`/api/v1/intelligence/insights/${sessionId}`);
            const el = document.getElementById('intel-insights');
            el.innerHTML = `
                <div class="card">
                    <h4>Strengths</h4>
                    <ul>${(d.strengths || []).map(s => `<li class="text-sm">${s}</li>`).join('') || '<li class="text-muted">None</li>'}</ul>
                </div>
                <div class="card">
                    <h4>Improvements</h4>
                    <ul>${(d.improvements || []).map(s => `<li class="text-sm">${s}</li>`).join('') || '<li class="text-muted">None</li>'}</ul>
                </div>
                <div class="card">
                    <h4>Next Steps</h4>
                    <ul>${(d.next_steps || []).map(s => `<li class="text-sm">${s}</li>`).join('') || '<li class="text-muted">None</li>'}</ul>
                </div>
            `;
        } catch (e) { toast(e.message, 'error'); }
    }
};
