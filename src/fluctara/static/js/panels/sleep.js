window.sleepPanel = {
    async activate() { await this.loadStages(); await this.loadSessions(); },
    deactivate() {},

    async loadStages() {
        try {
            const d = await api.get('/api/v1/sleep/stages');
            const el = document.getElementById('sleep-stages');
            el.innerHTML = Object.entries(d.stages).map(([k, v]) =>
                `<span class="badge badge-blue">${k.toUpperCase()} ${v.low_hz}-${v.high_hz}Hz</span>`
            ).join(' ');
        } catch (e) { toast(e.message, 'error'); }
    },

    async startSleep() {
        const target = document.getElementById('sleep-target').value || 'n3';
        try {
            const d = await api.post(`/api/v1/sleep/sessions/start?target_stage=${target}`);
            document.getElementById('sleep-session-id').textContent = d.session_id;
            toast('Sleep session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async updateStage() {
        const sid = document.getElementById('sleep-session-id').textContent;
        if (!sid || sid === '--') { toast('No active session', 'warn'); return; }
        const stage = document.getElementById('sleep-current-stage').value;
        try {
            const d = await api.post(`/api/v1/sleep/sessions/${sid}/stage`, { stage, duration_min: 5 });
            document.getElementById('sleep-rec-freq').textContent = `${d.recommended_frequency.toFixed(1)} Hz`;
            document.getElementById('sleep-deep').textContent = `${d.total_deep_min.toFixed(0)} min`;
            document.getElementById('sleep-rem').textContent = `${d.total_rem_min.toFixed(0)} min`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async stopSleep() {
        const sid = document.getElementById('sleep-session-id').textContent;
        if (!sid || sid === '--') return;
        try {
            const d = await api.post(`/api/v1/sleep/sessions/${sid}/stop`);
            document.getElementById('sleep-score').textContent = d.sleep_score;
            toast('Sleep session ended', 'success');
            await this.loadSessions();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadSessions() {
        try {
            const d = await api.get('/api/v1/sleep/sessions?limit=10');
            const el = document.getElementById('sleep-history');
            if (!d.sessions.length) { el.innerHTML = '<p class="text-muted">No sessions</p>'; return; }
            el.innerHTML = `<table><thead><tr><th>ID</th><th>Target</th><th>Deep</th><th>REM</th><th>Score</th></tr></thead><tbody>
                ${d.sessions.map(s => `<tr><td class="mono text-sm">${s.session_id.substring(0, 8)}</td><td>${s.target_stage}</td><td>${s.total_deep_min.toFixed(0)}m</td><td>${s.total_rem_min.toFixed(0)}m</td><td class="mono">${s.sleep_score}</td></tr>`).join('')}
            </tbody></table>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async getCircadianRec() {
        const uid = document.getElementById('sleep-user-id').value || 'default';
        const hour = parseInt(document.getElementById('sleep-hour').value) || new Date().getHours();
        try {
            const d = await api.get(`/api/v1/sleep/circadian/${uid}/recommend?hour=${hour}`);
            document.getElementById('sleep-circadian-rec').innerHTML = `
                <div class="card"><div class="flex-between">
                    <span class="badge badge-blue">${d.phase}</span>
                    <span class="mono">${d.frequency} Hz</span>
                </div><p class="text-sm" style="margin-top:4px">${d.description}</p>
                <p class="text-sm text-muted">Protocol: ${d.protocol}</p></div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async startDream() {
        const protocol = document.getElementById('sleep-dream-proto').value || 'lucid_induction';
        try {
            const d = await api.post(`/api/v1/sleep/dreams/start?protocol=${protocol}`);
            document.getElementById('sleep-dream-id').textContent = d.session_id;
            toast('Dream session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
