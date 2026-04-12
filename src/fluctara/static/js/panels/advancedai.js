window.advancedaiPanel = {
    async activate() {
        await Promise.all([this.loadBiorhythm('demo_user'), this.loadStyles()]);
    },
    deactivate() {},

    async setBirthDate() {
        const date = document.getElementById('aa-birthdate').value;
        if (!date) { toast('Enter a birth date', 'warn'); return; }
        try {
            await api.post('/api/v1/advancedai/biorhythm/set-birthdate', { user_id: 'demo_user', birth_date: date });
            toast('Birth date saved', 'success');
            await this.loadBiorhythm('demo_user');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadBiorhythm(user_id) {
        try {
            const d = await api.get(`/api/v1/advancedai/biorhythm/${user_id}`);
            const cycles = ['physical', 'emotional', 'intellectual', 'intuitive'];
            const colors = { physical: '#e74c3c', emotional: '#3498db', intellectual: '#2ecc71', intuitive: '#9b59b6' };
            document.getElementById('aa-biorhythm').innerHTML = cycles.map(c => {
                const val = d[c] ?? 0;
                const pct = Math.round((val + 1) * 50);
                return `<div style="margin-bottom:6px">
                    <div class="flex-between text-sm"><span>${c}</span><span class="mono">${val.toFixed(2)}</span></div>
                    <div style="background:var(--border);border-radius:4px;height:8px">
                        <div style="width:${pct}%;background:${colors[c]};height:8px;border-radius:4px"></div>
                    </div>
                </div>`;
            }).join('');
        } catch { /* 404 expected when birth date not set */ }
    },

    async getRecommendation() {
        const goals = document.getElementById('aa-goals').value.split(',').map(s => s.trim()).filter(Boolean);
        try {
            const d = await api.post('/api/v1/advancedai/recommend', { user_id: 'demo_user', goals });
            document.getElementById('aa-rec').innerHTML = `<div class="card">
                <div class="flex-between"><h4>${d.recommended_protocol}</h4><span class="badge badge-blue">${d.confidence ?? ''}</span></div>
                <p class="text-sm text-muted">${d.recommended_goal} — ${d.reasoning || ''}</p>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async generateProtocol() {
        const goal = document.getElementById('aa-goal').value.trim();
        if (!goal) { toast('Enter a goal', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/advancedai/protocol/generate', { goal });
            document.getElementById('aa-protocol').innerHTML = `<div class="card">
                <div class="grid-2 text-sm">
                    <div><span class="text-muted">Frequency:</span> <span class="mono">${d.beat_frequency} Hz</span></div>
                    <div><span class="text-muted">Duration:</span> <span class="mono">${d.session_duration} min</span></div>
                    <div><span class="text-muted">Reasoning:</span> ${d.generation_reasoning || '--'}</div>
                    <div><span class="text-muted">Modulation:</span> <span class="mono">${d.modulation_depth ?? '--'}</span></div>
                </div>
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async sendChat() {
        const msg = document.getElementById('aa-msg').value.trim();
        const style = document.getElementById('aa-style').value;
        if (!msg) return;
        try {
            const d = await api.post('/api/v1/advancedai/coach/chat', { user_id: 'demo_user', message: msg, style });
            const el = document.getElementById('aa-chat');
            el.innerHTML += `<div class="text-sm" style="margin-bottom:4px"><span class="text-muted">You:</span> ${msg}</div>
                <div class="text-sm" style="margin-bottom:8px"><span class="badge badge-blue">Coach</span> ${d.message}</div>`;
            document.getElementById('aa-msg').value = '';
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadStyles() {
        try {
            const d = await api.get('/api/v1/advancedai/coach/styles');
            const sel = document.getElementById('aa-style');
            sel.innerHTML = (d.styles || []).map(s => `<option value="${s}">${s}</option>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadSchedule() {
        try {
            const d = await api.get('/api/v1/advancedai/schedule/demo_user');
            const el = document.getElementById('aa-schedule');
            if (!el) return;
            const slots = d.slots || d.schedule || [];
            el.innerHTML = slots.map(s => `
                <div class="flex-between text-sm" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span>${s.time || s.hour || '--'}</span>
                    <span>${s.activity || s.recommendation || '--'}</span>
                    <span class="mono">${s.score?.toFixed(1) ?? ''}</span>
                </div>
            `).join('') || '<p class="text-muted">No schedule data</p>';
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadForecast() {
        try {
            const d = await api.get('/api/v1/advancedai/biorhythm/forecast/demo_user?days=7');
            const el = document.getElementById('aa-forecast');
            if (!el) return;
            const days = d.forecast || [];
            el.innerHTML = days.map(day => {
                const p = Math.round((day.physical + 1) * 50);
                const e = Math.round((day.emotional + 1) * 50);
                const i = Math.round((day.intellectual + 1) * 50);
                return `<div class="text-sm" style="margin-bottom:4px">
                    <span class="mono">${day.date || '--'}</span>
                    <span style="display:inline-block;width:40px;text-align:right;color:#e74c3c">${p}%</span>
                    <span style="display:inline-block;width:40px;text-align:right;color:#3498db">${e}%</span>
                    <span style="display:inline-block;width:40px;text-align:right;color:#2ecc71">${i}%</span>
                </div>`;
            }).join('') || '<p class="text-muted">Set birth date first</p>';
        } catch { /* expected when no birth date */ }
    },

    async loadOutcomes() {
        try {
            const d = await api.get('/api/v1/advancedai/outcomes/demo_user');
            const el = document.getElementById('aa-outcomes');
            if (!el) return;
            const outcomes = d.outcomes || [];
            el.innerHTML = outcomes.slice(0, 5).map(o => `
                <div class="card" style="margin-bottom:4px">
                    <div class="flex-between text-sm">
                        <strong>${o.goal || o.protocol || '--'}</strong>
                        <span class="mono">${(o.effectiveness || 0).toFixed(1)}</span>
                    </div>
                    <div class="text-sm text-muted">${o.notes || o.feedback || ''}</div>
                </div>
            `).join('') || '<p class="text-muted">No session outcomes recorded</p>';
        } catch (e) { toast(e.message, 'error'); }
    }
};
