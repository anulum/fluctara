window.orchestratorPanel = {
    _ws: null,
    _gauge: null,
    _timeline: null,
    _tickInterval: null,

    activate() {
        if (!this._gauge) {
            this._gauge = createGauge(document.getElementById('orch-gauge-wrap'), { label: 'EVS', size: 140 });
        }
        const canvas = document.getElementById('orch-timeline');
        if (!this._timeline && canvas) {
            this._timeline = createTimeline(canvas, { maxPoints: 200, label: 'Session EVS' });
        }
        this._ws = new FluctaraWS('/ws/orchestrator').connect();
        this._ws.on('session_started', (d) => this._onStarted(d));
        this._ws.on('session_aborted', (d) => this._onComplete(d));
        this._ws.on('tick_result', (d) => this._onTick(d));
        this._ws.on('status', (d) => this._renderStatus(d));
        this._ws.on('error', (d) => toast(d.msg, 'error'));
        this._refreshStatus();
    },

    deactivate() {
        this._stopTicking();
        if (this._ws) this._ws.close();
    },

    startSession() {
        const goal = document.getElementById('orch-goal').value;
        const duration = parseFloat(document.getElementById('orch-duration').value) || 600;
        const baseline = parseFloat(document.getElementById('orch-baseline').value) || 30;
        const cooldown = parseFloat(document.getElementById('orch-cooldown').value) || 30;
        this._ws.send({
            action: 'start',
            goal,
            device_type: 'synthetic_eeg',
            baseline_duration_s: baseline,
            target_duration_s: duration,
            cooldown_s: cooldown,
        });
    },

    abortSession() {
        this._stopTicking();
        this._ws.send({ action: 'abort' });
    },

    _onStarted(d) {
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
        if (d.protocol_id) document.getElementById('orch-protocol').textContent = d.protocol_id;
        document.getElementById('orch-elapsed').textContent = `${d.elapsed_s ?? 0}s`;
        document.getElementById('orch-adaptation-count').textContent = d.adaptation_count ?? 0;
    },

    _renderState(state) {
        const el = document.getElementById('orch-state');
        const colors = { idle: 'badge-blue', baseline: 'badge', adapting: 'badge', entraining: 'badge-green', cooldown: 'badge', complete: 'badge-green' };
        el.textContent = state.toUpperCase();
        el.className = `badge ${colors[state] || 'badge'}`;
        const running = state !== 'idle' && state !== 'complete';
        document.getElementById('orch-start-btn').classList.toggle('hidden', running);
        document.getElementById('orch-abort-btn').classList.toggle('hidden', !running);
        document.getElementById('orch-config').classList.toggle('hidden', running);
    }
};
