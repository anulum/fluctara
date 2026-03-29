window.scpnPanel = {
    _ws: null,
    _rGauge: null,
    _timeline: null,
    _initialized: false,

    activate() {
        if (!this._rGauge) {
            this._rGauge = createGauge(document.getElementById('scpn-r-gauge'), { label: 'R Global', size: 140 });
        }
        const canvas = document.getElementById('scpn-timeline');
        if (!this._timeline && canvas) {
            this._timeline = createTimeline(canvas, { maxPoints: 200, lineColor: 'var(--accent-purple)', label: 'R_global' });
        }
        this._ws = new FluctaraWS('/ws/scpn').connect();
        this._ws.on('initialized', () => { this._initialized = true; toast('SCPN initialized', 'success'); });
        this._ws.on('upde_snapshot', (d) => this._onSnapshot(d));
        this._ws.on('audio_mapping', (d) => this._onAudio(d));
        this._ws.on('sec_snapshot', (d) => this._onSEC(d));
        this._ws.on('run_complete', (d) => { toast(`Run complete: ${d.total_steps} steps`, 'info'); });
        this._ws.on('reset', () => { this._initialized = false; toast('SCPN reset', 'info'); });
    },

    deactivate() { if (this._ws) this._ws.close(); },

    init() {
        const dt = parseFloat(document.getElementById('scpn-dt').value) || 0.01;
        this._ws.send({ action: 'init', dt });
    },

    step() {
        const n = parseInt(document.getElementById('scpn-nsteps').value) || 10;
        this._ws.send({ action: 'step', n_steps: n });
    },

    run() {
        const n = parseInt(document.getElementById('scpn-run-steps').value) || 100;
        this._ws.send({ action: 'run', n_steps: n, emit_every: Math.max(1, Math.floor(n / 20)) });
    },

    sec() { this._ws.send({ action: 'sec' }); },
    audio() { this._ws.send({ action: 'audio' }); },
    reset() { this._ws.send({ action: 'reset' }); },

    _onSnapshot(d) {
        const data = d.data || d;
        const r = data.r_global ?? 0;
        if (this._rGauge) this._rGauge.update(r, 1);
        if (this._timeline) this._timeline.push(r);
        document.getElementById('scpn-step-count').textContent = data.step_count ?? '--';
        document.getElementById('scpn-time').textContent = data.t?.toFixed(3) ?? '--';
        this._renderPhaseRing(data.theta || []);
    },

    _onAudio(d) {
        const data = d.data || d;
        document.getElementById('scpn-beat-hz').textContent = data.beat_hz?.toFixed(2) ?? '--';
        document.getElementById('scpn-band').textContent = data.brainwave_band ?? '--';
        document.getElementById('scpn-spatial').textContent = data.spatial_angle_deg?.toFixed(1) ?? '--';
        document.getElementById('scpn-intensity').textContent = data.entrainment_intensity?.toFixed(3) ?? '--';
        const theurgic = data.theurgic_mode ?? false;
        document.getElementById('scpn-theurgic').textContent = theurgic ? 'ACTIVE' : 'off';
        document.getElementById('scpn-theurgic').className = theurgic ? 'badge badge-purple' : 'badge';
    },

    _onSEC(d) {
        const data = d.data || d;
        document.getElementById('scpn-sec-v').textContent = data.v?.toFixed(4) ?? '--';
        document.getElementById('scpn-sec-dvdt').textContent = data.dv_dt?.toFixed(6) ?? '--';
        document.getElementById('scpn-sec-coherence').textContent = data.coherence_score?.toFixed(4) ?? '--';
    },

    _renderPhaseRing(theta) {
        const svg = document.getElementById('scpn-phase-ring');
        if (!svg || !theta.length) return;
        const cx = 140, cy = 140, r = 110;
        const n = theta.length;
        let html = '';
        const colors = ['#6366f1','#8b5cf6','#a855f7','#d946ef','#ec4899','#f43f5e','#ef4444','#f97316','#f59e0b','#eab308','#84cc16','#22c55e','#14b8a6','#06b6d4','#3b82f6','#6366f1'];
        for (let i = 0; i < n; i++) {
            const angle = (2 * Math.PI * i / n) - Math.PI / 2;
            const x = cx + r * Math.cos(angle);
            const y = cy + r * Math.sin(angle);
            const phase = ((theta[i] % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI);
            const nodeR = 8 + 6 * (phase / (2 * Math.PI));
            html += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${nodeR.toFixed(1)}" fill="${colors[i % 16]}" opacity="0.8"/>`;
            html += `<text x="${x.toFixed(1)}" y="${(y + nodeR + 12).toFixed(1)}" class="phase-label">L${i + 1}</text>`;
        }
        svg.innerHTML = html;
    }
};
