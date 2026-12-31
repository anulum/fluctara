// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Synthetic EEG session controls

window.orchestratorPanel = {
    _ws: null,
    _gauge: null,
    _timeline: null,
    _tickInterval: null,

    /** Load status on the socket's open event, including after a transport reconnect. */
    activate() {
        if (!this._gauge) {
            this._gauge = createGauge(document.getElementById('orch-gauge-wrap'), { label: 'EVS', size: 140 });
        }
        const canvas = document.getElementById('orch-timeline');
        if (!this._timeline && canvas) {
            this._timeline = createTimeline(canvas, { maxPoints: 200, label: 'Session EVS' });
        }
        const socket = new FluctaraWS('/ws/orchestrator');
        this._ws = socket;
        const current = callback => data => {
            if (this._ws === socket) callback(data);
        };
        this._waiting('CONNECTING');
        socket.on('connected', current(() => this._refreshStatus()));
        socket.on('disconnected', current(() => {
            this._stopTicking();
            this._waiting('DISCONNECTED');
        }));
        socket.on('session_started', current(d => this._onStarted(d)));
        socket.on('session_aborted', current(d => this._onComplete(d)));
        socket.on('tick_result', current(d => this._onTick(d)));
        socket.on('status', current(d => this._renderStatus(d)));
        socket.on('error', current(d => {
            this._stopTicking();
            this._notice(d.code === 'privacy_choice_required'
                ? 'Biometric consent is required. The simulation has stopped sending samples.'
                : d.msg);
            this._refreshStatus();
        }));
        socket.connect();
    },

    /** Close this visit's stream and retire callbacks before another session can open. */
    deactivate() {
        this._stopTicking();
        this._ws.close();
        this._ws = null;
    },

    /** A WebSocket cannot accept commands while connecting or while a reply is pending. */
    _waiting(state) {
        document.getElementById('orch-state').textContent = state;
        document.getElementById('orch-start-btn').disabled = true;
        document.getElementById('orch-abort-btn').disabled = true;
    },

    /** Report a refusal where the user can still read it after a toast disappears. */
    _notice(message) {
        document.getElementById('orch-summary').textContent = message;
        toast(message, 'warn');
    },

    /** This session sends synthetic samples. Check the same choice required by the tick endpoint. */
    async startSession() {
        const socket = this._ws;
        this._waiting('CHECKING');
        try {
            const consent = await api.post('/api/v1/privacy/processing/check', {
                purpose: 'PUR-BIOMETRIC', action: 'collect',
            });
            if (this._ws !== socket) return;
            if (consent.allowed !== true) {
                this._notice('Biometric consent is required to send simulated samples.');
                this._refreshStatus();
                return;
            }
            this._waiting('STARTING');
            socket.send({
                action: 'start',
                goal: document.getElementById('orch-goal').value,
                device_type: 'synthetic_eeg',
                baseline_duration_s: document.getElementById('orch-baseline').valueAsNumber,
                target_duration_s: document.getElementById('orch-duration').valueAsNumber,
                cooldown_s: document.getElementById('orch-cooldown').valueAsNumber,
            });
        } catch (e) {
            if (this._ws !== socket) return;
            this._notice('Could not check your privacy choice. Please try again.');
            this._refreshStatus();
        }
    },

    /** Stop sample delivery immediately and wait for the server's confirmation. */
    abortSession() {
        this._stopTicking();
        this._waiting('STOPPING');
        this._ws.send({ action: 'abort' });
    },

    _onStarted(d) {
        document.getElementById('orch-summary').textContent = 'Simulation running with synthetic EEG.';
        toast('Session started — capturing baseline', 'success');
        this._renderState(d.state);
        this._startTicking();
    },

    _startTicking() {
        this._stopTicking();
        this._tickInterval = setInterval(() => {
            const hz = parseFloat(document.getElementById('orch-target-hz')?.value) || 10;
            const n = 64;
            const t = Array.from({ length: n }, (_, i) => i / 256);
            const eeg = t.map(ti => Math.sin(2 * Math.PI * hz * ti) * 50 + (Math.random() - 0.5) * 30);
            this._ws.send({ action: 'tick', data: { eeg_channels: [eeg] } });
        }, 250);
    },

    _stopTicking() {
        if (this._tickInterval) { clearInterval(this._tickInterval); this._tickInterval = null; }
    },

    _onTick(d) {
        this._renderState(d.state);
        const score = d.evs_score ?? null;
        if (score !== null) {
            if (this._gauge) this._gauge.update(score);
            if (this._timeline) this._timeline.push(score);
            document.getElementById('orch-evs-score').textContent = score.toFixed(1);
        }
        if (d.adaptation) {
            const el = document.getElementById('orch-adaptation-count');
            el.textContent = parseInt(el.textContent || '0') + 1;
        }
        if (d.state === 'complete') this._onComplete(d);
    },

    _onComplete(d) {
        this._stopTicking();
        this._renderState('complete');
        const el = document.getElementById('orch-summary');
        el.innerHTML = `<div class="grid-4">
            <div class="metric-card"><div class="stat-value">${d.evs_grade ?? '--'}</div><div class="stat-label">EVS Grade</div></div>
            <div class="metric-card"><div class="stat-value">${d.evs_avg?.toFixed(1) ?? '--'}</div><div class="stat-label">Avg EVS</div></div>
            <div class="metric-card"><div class="stat-value">${d.evs_peak?.toFixed(1) ?? '--'}</div><div class="stat-label">Peak EVS</div></div>
            <div class="metric-card"><div class="stat-value">${d.duration_s?.toFixed(0) ?? '--'}s</div><div class="stat-label">Duration</div></div>
        </div>
        <div style="margin-top:var(--space-md)">
            <div class="text-sm text-muted">Adaptations: ${d.adaptation_count ?? 0} &middot; Telemetry: ${d.telemetry_count ?? 0} &middot; ${d.aborted ? 'ABORTED' : 'COMPLETED'}</div>
            ${d.recommendations?.length ? '<h4 style="margin-top:var(--space-sm)">Recommendations</h4>' + d.recommendations.map(r => `<div class="text-sm"><span class="badge">${r.protocol_id}</span> ${r.reason} (${(r.confidence * 100).toFixed(0)}%)</div>`).join('') : ''}
            ${d.insights?.strengths?.length ? '<h4 style="margin-top:var(--space-sm)">Insights</h4>' + d.insights.strengths.map(s => `<div class="text-sm" style="color:var(--accent-green)">+ ${s}</div>`).join('') + (d.insights.improvements || []).map(s => `<div class="text-sm" style="color:var(--warning)">- ${s}</div>`).join('') : ''}
        </div>`;
        this._refreshStatus();
    },

    _refreshStatus() { this._ws.send({ action: 'status' }); },

    _renderStatus(d) {
        this._renderState(d.state);
        document.getElementById('orch-protocol').textContent = d.protocol_id || '--';
        document.getElementById('orch-elapsed').textContent = `${d.elapsed_s ?? 0}s`;
        document.getElementById('orch-adaptation-count').textContent = d.adaptation_count ?? 0;
    },

    _renderState(state) {
        const el = document.getElementById('orch-state');
        const colors = { idle: 'badge-blue', baseline: 'badge', adapting: 'badge', entraining: 'badge-green', cooldown: 'badge', complete: 'badge-green' };
        el.textContent = state.toUpperCase();
        el.className = `badge ${colors[state] || 'badge'}`;
        const running = state !== 'idle' && state !== 'complete';
        document.getElementById('orch-start-btn').disabled = running;
        document.getElementById('orch-abort-btn').disabled = !running;
        document.getElementById('orch-start-btn').classList.toggle('hidden', running);
        document.getElementById('orch-abort-btn').classList.toggle('hidden', !running);
        document.getElementById('orch-config').classList.toggle('hidden', running);
    }
};
