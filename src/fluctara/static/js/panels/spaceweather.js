// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Space Weather Panel (Phase 6)
window.spaceweatherPanel = {
    async activate() {
        await Promise.all([this._loadCurrent(), this._loadAlerts(), this._loadRecommendations()]);
    },
    deactivate() {},

    async _loadCurrent() {
        try {
            const d = await api.get('/api/v1/spaceweather/current');
            const el = document.getElementById('sw-current');
            el.innerHTML = `
                <div class="grid-3">
                    <div class="metric-card">
                        <div class="stat-value mono">${d.kp_index ?? '--'}</div>
                        <div class="stat-label">Kp Index</div>
                    </div>
                    <div class="metric-card">
                        <div class="stat-value mono">${d.solar_wind_speed ?? '--'}</div>
                        <div class="stat-label">Solar Wind (km/s)</div>
                    </div>
                    <div class="metric-card">
                        <div class="stat-value mono">${d.bz_component?.toFixed(1) ?? '--'}</div>
                        <div class="stat-label">Bz (nT)</div>
                    </div>
                </div>
                <div class="grid-2" style="margin-top:var(--space-sm)">
                    <div class="metric-card">
                        <div class="stat-value mono">${d.geomagnetic_storm_level || 'quiet'}</div>
                        <div class="stat-label">Storm Level</div>
                    </div>
                    <div class="metric-card">
                        <div class="stat-value mono">${d.schumann_resonance?.toFixed(2) ?? '--'} Hz</div>
                        <div class="stat-label">Schumann Resonance</div>
                    </div>
                </div>
            `;
        } catch (e) { toast('Failed to load space weather', 'error'); }
    },

    async _loadAlerts() {
        try {
            const d = await api.get('/api/v1/spaceweather/alerts/evaluate');
            const el = document.getElementById('sw-alerts');
            const alerts = d.alerts || [];
            if (!alerts.length) {
                el.innerHTML = '<p class="text-muted">No active alerts</p>';
                return;
            }
            el.innerHTML = alerts.map(a => {
                const color = a.severity === 'high' ? 'var(--danger)' : a.severity === 'medium' ? 'var(--warning)' : 'var(--info)';
                return `<div class="card" style="border-left:3px solid ${color};margin-bottom:4px">
                    <div class="flex-between">
                        <span class="text-sm"><strong>${a.type || 'Alert'}</strong></span>
                        <span class="badge" style="background:${color}">${a.severity}</span>
                    </div>
                    <div class="text-sm text-muted">${a.message || a.description || ''}</div>
                </div>`;
            }).join('');
        } catch { document.getElementById('sw-alerts').innerHTML = '<p class="text-muted">--</p>'; }
    },

    async _loadRecommendations() {
        try {
            const d = await api.get('/api/v1/spaceweather/recommendations');
            const el = document.getElementById('sw-recommendations');
            const recs = d.recommendations || [];
            el.innerHTML = recs.map(r => `
                <div class="card" style="margin-bottom:4px">
                    <div class="text-sm"><strong>${r.category || r.type || 'General'}</strong></div>
                    <div class="text-sm text-muted">${r.recommendation || r.message || ''}</div>
                </div>
            `).join('') || '<p class="text-muted">No recommendations</p>';
        } catch { document.getElementById('sw-recommendations').innerHTML = '<p class="text-muted">--</p>'; }
    },

    async loadHistory() {
        try {
            const d = await api.get('/api/v1/spaceweather/history');
            const el = document.getElementById('sw-history');
            const entries = d.history || d.entries || [];
            el.innerHTML = `<table>
                <thead><tr><th>Time</th><th>Kp</th><th>Wind</th><th>Bz</th></tr></thead>
                <tbody>${entries.slice(0, 20).map(e => `<tr>
                    <td class="text-sm">${e.timestamp || '--'}</td>
                    <td class="mono">${e.kp_index ?? '--'}</td>
                    <td class="mono">${e.solar_wind_speed ?? '--'}</td>
                    <td class="mono">${e.bz_component?.toFixed(1) ?? '--'}</td>
                </tr>`).join('')}</tbody>
            </table>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async checkCorrelation() {
        const userId = document.getElementById('sw-user').value.trim() || 'demo_user';
        try {
            const d = await api.get(`/api/v1/spaceweather/correlations/${userId}`);
            const el = document.getElementById('sw-correlation');
            el.innerHTML = `<div class="card">
                <h4>HRV-Geomagnetic Correlation</h4>
                <div class="grid-2 text-sm" style="margin-top:4px">
                    <div>Correlation: <span class="mono">${d.correlation?.toFixed(3) ?? '--'}</span></div>
                    <div>Significance: <span class="mono">${d.p_value?.toFixed(3) ?? '--'}</span></div>
                    <div>Samples: <span class="mono">${d.sample_count ?? 0}</span></div>
                    <div>Sensitivity: <span class="mono">${d.sensitivity || '--'}</span></div>
                </div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
