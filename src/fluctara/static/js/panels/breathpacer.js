// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Breath Pacer Panel (Phase 6)
window.breathpacerPanel = {
    _ws: null,
    _sessionId: null,
    _animFrame: null,

    async activate() {
        await this._loadStatus();
        await this._loadPatterns();
    },

    deactivate() {
        if (this._ws) this._ws.close();
        if (this._animFrame) cancelAnimationFrame(this._animFrame);
    },

    async _loadStatus() {
        try {
            const d = await api.get('/api/v2/breath-pacer/status');
            document.getElementById('bp-status').textContent = d.available ? 'Available' : 'Unavailable';
        } catch { document.getElementById('bp-status').textContent = '--'; }
    },

    async _loadPatterns() {
        try {
            const d = await api.get('/api/v2/breath-pacer/patterns');
            const el = document.getElementById('bp-patterns');
            const patterns = d.patterns || d;
            el.innerHTML = patterns.map(p => `
                <div class="card" style="cursor:pointer" onclick="breathpacerPanel.selectPattern('${p.pattern_id || p.id}')">
                    <h4>${p.name || p.pattern_id}</h4>
                    <div class="text-sm text-muted">${p.description || ''}</div>
                    <div class="grid-3 text-sm mono" style="margin-top:4px">
                        <div>In: ${p.inhale_s || p.inhale || '--'}s</div>
                        <div>Hold: ${p.hold_s || p.hold || '--'}s</div>
                        <div>Out: ${p.exhale_s || p.exhale || '--'}s</div>
                    </div>
                </div>
            `).join('');
        } catch (e) { toast('Failed to load patterns', 'error'); }
    },

    selectPattern(id) {
        document.getElementById('bp-selected').textContent = id;
        document.getElementById('bp-start-btn').disabled = false;
    },

    async startSession() {
        const pattern = document.getElementById('bp-selected').textContent;
        if (!pattern || pattern === '--') { toast('Select a pattern first', 'warn'); return; }
        try {
            const d = await api.post('/api/v2/breath-pacer/session/start', { pattern_id: pattern, duration_seconds: 300 });
            this._sessionId = d.session_id;
            document.getElementById('bp-session-id').textContent = d.session_id;
            document.getElementById('bp-start-btn').classList.add('hidden');
            document.getElementById('bp-stop-btn').classList.remove('hidden');
            this._connectWs(d.session_id);
            toast('Session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async stopSession() {
        if (!this._sessionId) return;
        try {
            await api.post(`/api/v2/breath-pacer/session/${this._sessionId}/stop`);
            toast('Session stopped', 'info');
        } catch {}
        this._cleanup();
    },

    _connectWs(sessionId) {
        this._ws = new FluctaraWS(`/ws/breath-pacer/${sessionId}`).connect();
        this._ws.on('phase', (d) => this._renderPhase(d));
        this._ws.on('complete', () => { toast('Session complete', 'success'); this._cleanup(); });
    },

    _renderPhase(d) {
        const el = document.getElementById('bp-phase');
        if (!el) return;
        el.textContent = d.phase || '--';
        const progress = document.getElementById('bp-progress');
        if (progress) progress.style.width = `${(d.progress || 0) * 100}%`;
    },

    _cleanup() {
        if (this._ws) { this._ws.close(); this._ws = null; }
        this._sessionId = null;
        document.getElementById('bp-start-btn').classList.remove('hidden');
        document.getElementById('bp-stop-btn').classList.add('hidden');
        document.getElementById('bp-phase').textContent = 'idle';
    },

    async loadRecommendation() {
        try {
            const d = await api.get('/api/v2/breath-pacer/recommend');
            const el = document.getElementById('bp-recommend');
            el.innerHTML = `<div class="card">
                <h4>Recommended: ${d.pattern_id || d.recommended || '--'}</h4>
                <div class="text-sm text-muted">${d.reason || d.rationale || ''}</div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
