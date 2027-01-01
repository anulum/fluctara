// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Scripted replies, exercises and mood journal

const moodField = id => document.getElementById('th-mood-' + id);
const moodInputs = ['score', 'energy', 'anxiety', 'sleep'];
const moodChoice = 'Biometric consent is required for your mood journal.';

window.therapyPanel = {
    moodGeneration: 0,
    _sessionId: null,

    async activate() {
        await Promise.all([this.loadFrameworks(), this.loadMoodSummary()]);
        await Promise.all([this.loadAssessments(), this.loadExercises()]);
    },
    deactivate() { this._sessionId = null; this.clearMood(); },

    async loadFrameworks() {
        try {
            const d = await api.get('/api/v1/therapy/frameworks');
            const sel = document.getElementById('th-framework');
            sel.replaceChildren(...d.frameworks.map(f => new Option(f.name, f.id)));
        } catch (e) { toast(e.message, 'error'); }
    },

    async startSession() {
        const framework = document.getElementById('th-framework').value;
        try {
            const d = await api.post('/api/v1/therapy/session/start', { user_id: 'demo_user', framework });
            this._sessionId = d.id;
            document.getElementById('th-session-id').textContent = d.id;
            document.getElementById('th-messages').replaceChildren();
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
            const reply = d.response?.content || '';
            el.append(
                panelNode('div', 'card message-card', panelNode('div', 'text-sm text-muted', 'You'),
                    panelNode('div', '', content)),
                panelNode('div', 'card message-card reply',
                    panelNode('div', 'text-sm text-muted', 'Scripted reply'), panelNode('div', '', reply)));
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

    /** Invalidate pending replies and clear this account's journal on departure. */
    clearMood(message = '') {
        this.moodGeneration++;
        for (const name of moodInputs) moodField(name).value = moodField(name).defaultValue;
        moodField('log').disabled = false;
        moodField('summary').textContent = '';
        moodField('status').textContent = message;
    },

    /** Send no ratings until a fresh check permits the operation for this account. */
    async accessMood(write) {
        const generation = ++this.moodGeneration;
        const account = localStorage.getItem('fluctara_token');
        const current = () => generation === this.moodGeneration &&
            account === localStorage.getItem('fluctara_token');
        if (write) moodField('log').disabled = true;
        try {
            const decision = await api.post('/api/v1/privacy/processing/check', {
                purpose: 'PUR-BIOMETRIC', action: 'collect'
            });
            if (!current()) return;
            if (decision?.allowed !== true) return this.clearMood(moodChoice);
            if (write) {
                const fields = moodInputs.map(moodField);
                if (!fields.every(input => input.reportValidity())) return;
                const [score, energy, anxiety, sleep_hours] = fields.map(input => input.valueAsNumber);
                await api.post('/api/v1/therapy/mood/entry', { score, energy, anxiety, sleep_hours });
                if (!current()) return;
                toast('Mood logged', 'success');
            }
            const result = await api.get('/api/v1/therapy/mood/summary?days=7');
            if (!current()) return;
            moodField('status').textContent = '';
            moodField('summary').textContent = result.entries === 0 ? 'No entries this week.' :
                ['Mood ' + result.avg_score.toFixed(1), 'Energy ' + result.avg_energy.toFixed(1),
                    'Anxiety ' + result.avg_anxiety.toFixed(1), 'Sleep ' + result.avg_sleep_hours.toFixed(1) + ' h'].join(' · ');
        } catch (error) {
            if (current()) this.clearMood(error.message.startsWith('403:') ? moodChoice :
                'Unable to access your mood journal. Please try again.');
        } finally {
            if (current()) moodField('log').disabled = false;
        }
    },

    /** Save a check-in and refresh the weekly summary. */
    logMood() { return this.accessMood(true); },

    /** Read the authenticated account's weekly summary. */
    loadMoodSummary() { return this.accessMood(false); },

    async loadAssessments() {
        try {
            const d = await api.get('/api/v1/therapy/assessments');
            document.getElementById('th-assessments').replaceChildren(...(d.measures || []).map(a =>
                panelNode('div', 'flex-between list-entry',
                    panelNode('span', 'text-sm', a.name, ' — ', a.full_name),
                    a.available ? panelBadge('Available', 'blue') : panelBadge('Not offered: licence required'))));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadExercises() {
        try {
            const d = await api.get('/api/v1/therapy/exercises');
            document.getElementById('th-exercises').replaceChildren(...(d.exercises || []).map(x =>
                panelNode('div', 'card message-card',
                    panelNode('div', 'flex-between', panelNode('span', 'text-sm', x.name),
                        panelBadge(x.duration_minutes + ' min')),
                    panelNode('div', 'text-sm text-muted', x.description))));
        } catch (e) { toast(e.message, 'error'); }
    }
};

moodField('log').addEventListener('click', () => window.therapyPanel.logMood());
window.addEventListener('auth-expired', () => window.therapyPanel.clearMood());
window.addEventListener('storage', event => {
    if (event.key === 'fluctara_token' || event.key === null) window.therapyPanel.clearMood();
});
if (typeof BroadcastChannel !== 'undefined') {
    const channel = new BroadcastChannel('fluctara:privacy-withdrawal');
    channel.onmessage = event => {
        if (event.data === 'PUR-BIOMETRIC') window.therapyPanel.clearMood('Biometric consent withdrawn.');
    };
}
