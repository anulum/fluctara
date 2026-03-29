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

    _renderCompliance(c) {
        const el = document.getElementById('clin-compliance');
        el.innerHTML = `<div class="grid-4">
            <div class="metric-card"><div class="stat-value">${c.total_sessions ?? 0}</div><div class="stat-label">Sessions</div></div>
            <div class="metric-card"><div class="stat-value">${c.avg_duration?.toFixed(0) ?? '--'}s</div><div class="stat-label">Avg Duration</div></div>
            <div class="metric-card"><div class="stat-value">${c.avg_evs?.toFixed(1) ?? '--'}</div><div class="stat-label">Avg EVS</div></div>
            <div class="metric-card">
                <div class="stat-label">Grade Distribution</div>
                <div class="text-sm mono" style="margin-top:4px">${c.grade_distribution ? Object.entries(c.grade_distribution).map(([g, n]) => `${g}:${n}`).join(' ') : '--'}</div>
            </div>
        </div>`;
    },

    _renderOutcomes(outcomes) {
        const el = document.getElementById('clin-outcomes');
        if (!outcomes.length) { el.innerHTML = '<p class="text-muted">No outcomes recorded</p>'; return; }
        el.innerHTML = `<table>
            <thead><tr><th>Session</th><th>Protocol</th><th>Grade</th><th>EVS Avg</th><th>Duration</th><th>FHIR</th></tr></thead>
            <tbody>${outcomes.map(o => `<tr>
                <td class="mono text-sm">${(o.session_id || '').substring(0, 8)}</td>
                <td>${o.protocol_id || '--'}</td>
                <td><span class="badge badge-blue">${o.evs_grade || '--'}</span></td>
                <td class="mono">${o.evs_avg?.toFixed(1) ?? '--'}</td>
                <td class="mono">${o.duration_s?.toFixed(0) ?? '--'}s</td>
                <td><button class="btn btn-sm btn-secondary" onclick="clinicalPanel.fhir('${o.session_id}')">Export</button></td>
            </tr>`).join('')}</tbody>
        </table>`;
    },

    async fhir(sessionId) {
        try {
            const d = await api.get(`/api/v1/clinical/fhir/${sessionId}`);
            const blob = new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url; a.download = `fhir_${sessionId}.json`; a.click();
            toast('FHIR exported', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
