// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Coaching messages and session suggestions

window.advancedaiPanel = {
    async activate() {
        await Promise.all([this.loadBiorhythm(), this.loadStyles()]);
    },
    deactivate() {},

    async setBirthDate() {
        const date = document.getElementById('aa-birthdate').value;
        if (!date) { toast('Enter a birth date', 'warn'); return; }
        try {
            await api.post('/api/v1/advancedai/biorhythm/set-birthdate', { birth_date: date });
            toast('Birth date saved', 'success');
            await this.loadBiorhythm();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadBiorhythm() {
        try {
            const d = await api.get('/api/v1/advancedai/biorhythm');
            const cycles = ['physical', 'emotional', 'intellectual', 'intuitive'];
            const colors = { physical: '#e74c3c', emotional: '#3498db', intellectual: '#2ecc71', intuitive: '#9b59b6' };
            document.getElementById('aa-biorhythm').replaceChildren(...cycles.map(c => {
                const value = d[c] ?? 0;
                return panelNode('div', '',
                    panelNode('div', 'flex-between text-sm', panelNode('span', '', c),
                        panelNode('span', 'mono', value.toFixed(2))),
                    panelProgress(Math.round((value + 1) * 50), colors[c]));
            }));
        } catch { /* 404 expected when birth date not set */ }
    },

    async getRecommendation() {
        const goals = document.getElementById('aa-goals').value.split(',').map(s => s.trim()).filter(Boolean);
        try {
            const d = await api.post('/api/v1/advancedai/recommend', { goals });
            const title = panelNode('div', 'flex-between', panelNode('h4', '', d.recommended_protocol));
            if (d.confidence != null) title.append(panelBadge(d.confidence, 'blue'));
            document.getElementById('aa-rec').replaceChildren(panelNode('div', 'card', title,
                panelNode('p', 'text-sm text-muted', d.recommended_goal, ' — ', d.reasoning || '')));
        } catch (e) { toast(e.message, 'error'); }
    },

    async generateProtocol() {
        const goal = document.getElementById('aa-goal').value.trim();
        if (!goal) { toast('Enter a goal', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/advancedai/protocol/generate', { goal });
            const field = (label, value) => panelNode('div', '',
                panelNode('span', 'text-muted', label), ' ', panelNode('span', 'mono', value));
            const values = panelNode('div', 'grid-2 text-sm',
                field('Frequency:', d.beat_frequency + ' Hz'),
                field('Duration:', d.session_duration + ' min'),
                panelNode('div', '', panelNode('span', 'text-muted', 'Reasoning: '),
                    d.generation_reasoning || '--'),
                field('Modulation:', d.modulation_depth ?? '--'));
            document.getElementById('aa-protocol').replaceChildren(panelNode('div', 'card', values));
        } catch (e) { toast(e.message, 'error'); }
    },

    async sendChat() {
        const msg = document.getElementById('aa-msg').value.trim();
        const style = document.getElementById('aa-style').value;
        if (!msg) return;
        try {
            const d = await api.post('/api/v1/advancedai/coach/chat', { message: msg, style });
            const el = document.getElementById('aa-chat');
            el.append(
                panelNode('div', 'text-sm compact', panelNode('span', 'text-muted', 'You:'), ' ', msg),
                panelNode('div', 'text-sm message-card', panelBadge('Coach', 'blue'), ' ', d.message));
            const field = document.getElementById('aa-msg');
            if (field.value.trim() === msg) field.value = '';
            el.scrollTop = el.scrollHeight;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadStyles() {
        try {
            const d = await api.get('/api/v1/advancedai/coach/styles');
            const sel = document.getElementById('aa-style');
            sel.replaceChildren(...(d.styles || []).map(s => new Option(s, s)));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadSchedule() {
        try {
            const d = await api.get('/api/v1/advancedai/schedule/demo_user');
            const el = document.getElementById('aa-schedule');
            if (!el) return;
            const slots = d.slots || d.schedule || [];
            replacePanelList(el, slots.map(s => panelNode('div', 'flex-between text-sm list-entry',
                panelNode('span', '', s.time || s.hour || '--'),
                panelNode('span', '', s.activity || s.recommendation || '--'),
                panelNode('span', 'mono', s.score?.toFixed(1) ?? ''))), 'No schedule data');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadForecast() {
        try {
            const d = await api.get('/api/v1/advancedai/biorhythm/forecast?days=7');
            const el = document.getElementById('aa-forecast');
            if (!el) return;
            const days = d.forecast || [];
            const cycle = (value, colour) => {
                const cell = panelNode('span', 'cycle-value', Math.round((value + 1) * 50) + '%');
                cell.style.color = colour;
                return cell;
            };
            replacePanelList(el, days.map(day => panelNode('div', 'text-sm compact',
                panelNode('span', 'mono', day.date || '--'),
                cycle(day.physical, '#e74c3c'), cycle(day.emotional, '#3498db'),
                cycle(day.intellectual, '#2ecc71'))), 'Set birth date first');
        } catch { /* expected when no birth date */ }
    },

    async loadOutcomes() {
        try {
            const d = await api.get('/api/v1/advancedai/outcomes/demo_user');
            const el = document.getElementById('aa-outcomes');
            if (!el) return;
            const outcomes = d.outcomes || [];
            replacePanelList(el, outcomes.slice(0, 5).map(o => panelNode('div', 'card compact',
                panelNode('div', 'flex-between text-sm',
                    panelNode('strong', '', o.goal || o.protocol || '--'),
                    panelNode('span', 'mono', (o.effectiveness || 0).toFixed(1))),
                panelNode('div', 'text-sm text-muted', o.notes || o.feedback || ''))),
                'No session outcomes recorded');
        } catch (e) { toast(e.message, 'error'); }
    }
};
