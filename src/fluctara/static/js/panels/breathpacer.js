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
    _visible: false,
    _busy: false,

    /** Reconnect only to the compatibility session created from this panel. */
    async activate() {
        this._visible = true;
        if (this._sessionId) this._connectWs(this._sessionId);
        await Promise.all([this._loadStatus(), this._loadPatterns()]);
    },

    /** Leaving the panel closes observation. Stop remains an explicit action. */
    deactivate() {
        this._visible = false;
        this._ws?.close();
        this._ws = null;
    },

    async _loadStatus() {
        const el = document.getElementById('bp-status');
        const service = await api.get('/api/v2/breath-pacer/status').catch(() => null);
        el.textContent = service?.status === 'operational' ? 'Available' : 'Unavailable';
    },

    /** Preserve all phases in their supplied order, including any second inhale. */
    async _loadPatterns() {
        const el = document.getElementById('bp-patterns');
        try {
            const { patterns } = await api.get('/api/v2/breath-pacer/patterns');
            el.replaceChildren(...Object.entries(patterns).map(([id, pattern]) => {
                const phases = pattern.phases.map(([phase, seconds]) =>
                    `${phase.replaceAll('_', ' ')} ${seconds}s`);
                const button = panelButton('card panel-choice', () => this.selectPattern(id),
                    panelNode('span', 'choice-title', pattern.name),
                    panelNode('span', 'text-sm text-muted', pattern.description),
                    panelNode('span', 'text-sm mono', phases.join(' · ')));
                button.value = id;
                return button;
            }));
        } catch {
            el.replaceChildren(panelNode('p', 'text-muted', 'Could not load patterns.'));
        }
        this._updateControls();
    },

    /** A choice changes the selection only. The start button creates the session. */
    selectPattern(id) {
        document.getElementById('bp-selected').textContent = id;
        this._updateControls();
    },

    /** Prevent duplicate starts or a pattern change in a running session. */
    _updateControls() {
        const selected = document.getElementById('bp-selected').textContent;
        const choices = [...document.querySelectorAll('#bp-patterns button')];
        const running = this._sessionId !== null;
        for (const button of choices) {
            button.setAttribute('aria-pressed', String(button.value === selected));
            button.disabled = this._busy || running;
        }
        const start = document.getElementById('bp-start-btn');
        const stop = document.getElementById('bp-stop-btn');
        start.disabled = this._busy || running || !choices.some(button => button.value === selected);
        stop.disabled = this._busy || !running;
        start.classList.toggle('hidden', running);
        stop.classList.toggle('hidden', !running);
    },

    /** The compatibility REST endpoint accepts minutes and returns a session ID. */
    async startSession() {
        const pattern = document.getElementById('bp-selected').textContent;
        this._busy = true;
        this._updateControls();
        try {
            const data = await api.post('/api/v2/breath-pacer/session/start', {
                pattern_id: pattern, duration_minutes: 5,
            });
            this._sessionId = data.session_id;
            document.getElementById('bp-session-id').textContent = data.session_id;
            if (this._visible) this._connectWs(data.session_id);
            toast('Session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
        finally {
            this._busy = false;
            this._updateControls();
        }
    },

    /** Retain the stop action for a retry if the server fails to confirm it. */
    async stopSession() {
        this._busy = true;
        this._updateControls();
        try {
            await api.post(`/api/v2/breath-pacer/session/${this._sessionId}/stop`);
            this._cleanup();
            toast('Session stopped', 'info');
        } catch (e) { toast(e.message, 'error'); }
        finally {
            this._busy = false;
            this._updateControls();
        }
    },

    /** Ignore events from an earlier visit, including completion after a new start. */
    _connectWs(sessionId) {
        const socket = new FluctaraWS(`/api/v2/breath-pacer/ws/${sessionId}`);
        this._ws = socket;
        const current = callback => data => {
            if (socket === this._ws) callback(data);
        };
        socket.on('phase_update', current(data => {
            document.getElementById('bp-phase').textContent = data.phase;
            document.getElementById('bp-progress').style.width = `${data.progress * 100}%`;
        }));
        socket.on('session_complete', current(() => this._cleanup()));
        socket.on('disconnected', current(() => {
            document.getElementById('bp-phase').textContent = 'Reconnecting…';
        }));
        socket.connect();
    },

    /** Reset the observed session without discarding the chosen pattern. */
    _cleanup() {
        this._ws?.close();
        this._ws = null;
        this._sessionId = null;
        document.getElementById('bp-session-id').textContent = '--';
        document.getElementById('bp-phase').textContent = 'idle';
        document.getElementById('bp-progress').style.width = '0%';
        this._updateControls();
    },

    /** Show the catalogue response for the chosen goal without starting a session. */
    async loadRecommendation() {
        const goal = document.getElementById('bp-goal').value;
        try {
            const data = await api.get(`/api/v2/breath-pacer/recommend?goal=${encodeURIComponent(goal)}`);
            document.getElementById('bp-recommend').replaceChildren(panelNode('div', 'card',
                panelNode('h4', '', data.recommended_pattern.name),
                panelNode('div', 'text-sm text-muted', data.reason)));
        } catch (e) { toast(e.message, 'error'); }
    }
};
