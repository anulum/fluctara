window.evsPanel = {
    _ws: null,
    _gauge: null,
    _timeline: null,
    _sessionActive: false,

    activate() {
        if (!this._gauge) {
            this._gauge = createGauge(document.getElementById('evs-gauge-wrap'), { label: 'EVS Score', size: 160 });
        }
        const canvas = document.getElementById('evs-timeline');
        if (!this._timeline && canvas) {
            this._timeline = createTimeline(canvas, { maxPoints: 120, label: 'EVS over time' });
        }
        this._ws = new FluctaraWS('/ws/evs').connect();
        this._ws.on('configured', () => toast('EVS target configured', 'success'));
        this._ws.on('baseline_started', () => this._setPhase('baseline'));
        this._ws.on('baseline_finalized', (d) => this._onBaselineFinalized(d));
        this._ws.on('session_started', () => { this._sessionActive = true; this._setPhase('session'); });
        this._ws.on('evs_snapshot', (d) => this._onSnapshot(d));
        this._ws.on('batch_complete', () => {});
        this._ws.on('session_summary', (d) => this._onSummary(d));
        this._ws.on('reset', () => this._reset());
    },

    deactivate() {
        if (this._ws) this._ws.close();
    },

    configure() {
        const hz = parseFloat(document.getElementById('evs-target-hz').value) || 10;
        this._ws.send({ action: 'configure', target_hz: hz });
    },

    startBaseline() { this._ws.send({ action: 'baseline_start' }); },

    feedBaseline() {
        const n = 256;
        const voltages = Array.from({ length: n }, () => (Math.random() - 0.5) * 100);
        this._ws.send({ action: 'baseline_data', voltages });
    },

    finalizeBaseline() { this._ws.send({ action: 'baseline_finalize' }); },

    startSession() {
        const hz = parseFloat(document.getElementById('evs-target-hz').value) || 10;
        this._ws.send({ action: 'start', target_hz: hz });
    },

    feedSamples() {
        if (!this._sessionActive) return;
        const target = parseFloat(document.getElementById('evs-target-hz').value) || 10;
        const n = 256;
        const t = Array.from({ length: n }, (_, i) => i / 256);
        const voltages = t.map(ti => Math.sin(2 * Math.PI * target * ti) * 50 + (Math.random() - 0.5) * 20);
        this._ws.send({ action: 'samples', voltages });
    },

    stopSession() {
        this._ws.send({ action: 'stop' });
        this._sessionActive = false;
    },

    resetEngine() { this._ws.send({ action: 'reset' }); },

    _onSnapshot(d) {
        const score = d.evs_score ?? d.data?.evs_score ?? 0;
        if (this._gauge) this._gauge.update(score);
        if (this._timeline) this._timeline.push(score);
        const verified = d.is_verified ?? d.data?.is_verified ?? false;
        document.getElementById('evs-verified-badge').textContent = verified ? 'VERIFIED' : 'UNVERIFIED';
        document.getElementById('evs-verified-badge').className = verified ? 'badge badge-green' : 'badge badge-red';
        const bp = d.band_powers ?? d.data?.band_powers ?? {};
        this._renderBands(bp);
    },

    _onBaselineFinalized(d) {
        this._setPhase('ready');
        const baseline = d.baseline || d;
        toast(`Baseline captured: ${JSON.stringify(baseline).substring(0, 80)}`, 'success', 4000);
    },

    _onSummary(d) {
        const s = d.data || d;
        this._sessionActive = false;
        this._setPhase('summary');
        document.getElementById('evs-summary').innerHTML = `
            <div class="grid-4">
                <div class="metric-card"><div class="stat-value">${s.evs_avg?.toFixed(1) ?? '--'}</div><div class="stat-label">Avg EVS</div></div>
                <div class="metric-card"><div class="stat-value">${s.evs_peak?.toFixed(1) ?? '--'}</div><div class="stat-label">Peak EVS</div></div>
                <div class="metric-card"><div class="stat-value">${s.grade ?? '--'}</div><div class="stat-label">Grade</div></div>
                <div class="metric-card"><div class="stat-value">${s.verified_pct?.toFixed(0) ?? '--'}%</div><div class="stat-label">Verified %</div></div>
            </div>
        `;
    },

    _renderBands(bp) {
        const container = document.getElementById('evs-bands');
        if (!container) return;
        const bands = ['delta', 'theta', 'alpha', 'beta', 'gamma'];
        const colors = { delta: 'var(--band-delta)', theta: 'var(--band-theta)', alpha: 'var(--band-alpha)', beta: 'var(--band-beta)', gamma: 'var(--band-gamma)' };
        const maxPower = Math.max(...bands.map(b => bp[b] ?? 0), 0.01);
        container.innerHTML = bands.map(b => {
            const val = bp[b] ?? 0;
            const pct = (val / maxPower * 100).toFixed(1);
            return `<div class="band-bar-row">
                <span class="band-bar-label">${b}</span>
                <div class="band-bar-track"><div class="band-bar-fill" style="width:${pct}%;background:${colors[b]}"></div></div>
                <span class="band-bar-value">${val.toFixed(2)}</span>
            </div>`;
        }).join('');
    },

    _setPhase(phase) {
        document.getElementById('evs-phase').textContent = phase;
    },

    _reset() {
        if (this._gauge) this._gauge.update(0);
        if (this._timeline) this._timeline.clear();
        this._sessionActive = false;
        this._setPhase('idle');
        document.getElementById('evs-summary').innerHTML = '';
        toast('EVS reset', 'info');
    }
};
