window.therapyPanel = {
    _sessionId: null,

    async activate() {
        await Promise.all([this.loadFrameworks(), this.loadMoodSummary()]);
        await Promise.all([this.loadAssessments(), this.loadExercises()]);
    },
    deactivate() { this._sessionId = null; },

    async loadFrameworks() {
        try {
            const d = await api.get('/api/v1/therapy/frameworks');
            const sel = document.getElementById('th-framework');
            sel.innerHTML = d.frameworks.map(f => `<option value="${f.id}">${f.name}</option>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async startSession() {
        const framework = document.getElementById('th-framework').value;
        try {
            const d = await api.post('/api/v1/therapy/session/start', { user_id: 'demo_user', framework });
            this._sessionId = d.session_id;
            document.getElementById('th-session-id').textContent = d.session_id;
            document.getElementById('th-messages').innerHTML = '';
            toast('Session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async sendMessage() {
        if (!this._sessionId) { toast('Start a session first', 'warn'); return; }
        const content = document.getElementById('th-input').value.trim();
        if (!content) return;
        document.getElementById('th-input').value = '';
        try {
            const d = await api.post(`/api/v1/therapy/session/${this._sessionId}/message`, { text: content });
            const el = document.getElementById('th-messages');
            const reply = d.response?.content || d.response || '';
            el.innerHTML += `<div class="card" style="margin-bottom:var(--space-sm)">
                <div class="text-sm text-muted">You</div><div>${content}</div></div>
                <div class="card" style="margin-bottom:var(--space-sm);border-left:3px solid var(--primary)">
                <div class="text-sm text-muted">Therapist</div><div>${reply}</div></div>`;
            el.scrollTop = el.scrollHeight;
        } catch (e) { toast(e.message, 'error'); }
    },

    async endSession() {
        if (!this._sessionId) return;
        try {
            await api.post(`/api/v1/therapy/session/${this._sessionId}/end`);
            this._sessionId = null;
            document.getElementById('th-session-id').textContent = '--';
            toast('Session ended', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async logMood() {
        const score   = parseFloat(document.getElementById('th-mood-score').value);
        const energy  = parseFloat(document.getElementById('th-mood-energy').value);
        const anxiety = parseFloat(document.getElementById('th-mood-anxiety').value);
        const sleep_hours = parseFloat(document.getElementById('th-mood-sleep').value);
        try {
            await api.post('/api/v1/therapy/mood/entry', { user_id: 'demo_user', score, energy, anxiety, sleep_hours });
            toast('Mood logged', 'success');
            await this.loadMoodSummary();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadMoodSummary() {
        try {
            const d = await api.get('/api/v1/therapy/mood/summary/demo_user?days=7');
            document.getElementById('th-mood-summary').innerHTML = `<div class="grid-3">
                <div><span class="text-sm text-muted">Avg Mood</span><div class="mono">${(d.avg_score ?? 0).toFixed(1)}</div></div>
                <div><span class="text-sm text-muted">Avg Energy</span><div class="mono">${(d.avg_energy ?? 0).toFixed(1)}</div></div>
                <div><span class="text-sm text-muted">Avg Anxiety</span><div class="mono">${(d.avg_anxiety ?? 0).toFixed(1)}</div></div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadAssessments() {
        try {
            const d = await api.get('/api/v1/therapy/assessments');
            document.getElementById('th-assessments').innerHTML = (d.measures || []).map(a =>
                `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span class="text-sm">${a.name}</span>
                    <span class="badge badge-blue">${a.full_name}</span>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadExercises() {
        try {
            const d = await api.get('/api/v1/therapy/exercises');
            document.getElementById('th-exercises').innerHTML = (d.exercises || []).map(x =>
                `<div class="card" style="margin-bottom:var(--space-sm)">
                    <div class="flex-between"><span class="text-sm">${x.name}</span><span class="badge">${x.duration_minutes} min</span></div>
                    <div class="text-sm text-muted">${x.description}</div>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    }
};
