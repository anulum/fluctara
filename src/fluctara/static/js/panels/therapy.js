// Replies are templates, not a therapist; every server or user string is escaped before it
// reaches innerHTML.
function therapyEscape(value) {
    return String(value).replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch]);
}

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
            sel.innerHTML = d.frameworks.map(f => `<option value="${therapyEscape(f.id)}">${therapyEscape(f.name)}</option>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async startSession() {
        const framework = document.getElementById('th-framework').value;
        try {
            const d = await api.post('/api/v1/therapy/session/start', { user_id: 'demo_user', framework });
            this._sessionId = d.id;
            document.getElementById('th-session-id').textContent = d.id;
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
            const reply = d.response?.content || '';
            el.innerHTML += `<div class="card" style="margin-bottom:var(--space-sm)">
                <div class="text-sm text-muted">You</div><div>${therapyEscape(content)}</div></div>
                <div class="card" style="margin-bottom:var(--space-sm);border-left:3px solid var(--primary)">
                <div class="text-sm text-muted">Scripted reply</div><div>${therapyEscape(reply)}</div></div>`;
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
            document.getElementById('th-assessments').innerHTML = (d.measures || []).map(a =>
                `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span class="text-sm">${therapyEscape(a.name)} — ${therapyEscape(a.full_name)}</span>
                    <span class="badge ${a.available ? 'badge-blue' : ''}">${a.available ? 'Available' : 'Not offered: licence required'}</span>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadExercises() {
        try {
            const d = await api.get('/api/v1/therapy/exercises');
            document.getElementById('th-exercises').innerHTML = (d.exercises || []).map(x =>
                `<div class="card" style="margin-bottom:var(--space-sm)">
                    <div class="flex-between"><span class="text-sm">${therapyEscape(x.name)}</span><span class="badge">${x.duration_minutes} min</span></div>
                    <div class="text-sm text-muted">${therapyEscape(x.description)}</div>
                </div>`).join('');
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
