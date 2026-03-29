window.ssgfPanel = {
    _ws: null,
    _rGauge: null,
    _fiedlerGauge: null,
    _costTimeline: null,

    activate() {
        if (!this._rGauge) this._rGauge = createGauge(document.getElementById('ssgf-r-gauge'), { label: 'R Global', size: 120 });
        if (!this._fiedlerGauge) this._fiedlerGauge = createGauge(document.getElementById('ssgf-fiedler-gauge'), { label: 'Fiedler', size: 120 });
        const canvas = document.getElementById('ssgf-cost-timeline');
        if (!this._costTimeline && canvas) {
            this._costTimeline = createTimeline(canvas, { maxPoints: 100, lineColor: 'var(--accent-amber)', label: 'U_total' });
        }
        this._ws = new FluctaraWS('/ws/ssgf').connect();
        this._ws.on('initialized', (d) => toast('SSGF initialized', 'success'));
        this._ws.on('ssgf_step_log', (d) => this._onStepLog(d));
        this._ws.on('step_complete', (d) => toast(`${d.steps} outer steps complete`, 'info'));
        this._ws.on('audio_mapping', (d) => this._onAudio(d));
        this._ws.on('reset', () => toast('SSGF reset', 'info'));
    },

    deactivate() { if (this._ws) this._ws.close(); },

    init() {
        const n = parseInt(document.getElementById('ssgf-n').value) || 16;
        this._ws.send({ action: 'init', n });
    },

    step() {
        const n = parseInt(document.getElementById('ssgf-outer').value) || 5;
        this._ws.send({ action: 'step', n_outer: n });
    },

    audio() { this._ws.send({ action: 'audio' }); },
    reset() { this._ws.send({ action: 'reset' }); },

    _onStepLog(d) {
        const data = d.data || d;
        if (this._rGauge) this._rGauge.update(data.r_global ?? 0, 1);
        if (this._fiedlerGauge) this._fiedlerGauge.update(data.fiedler_value ?? 0, 1);
        if (this._costTimeline) this._costTimeline.push(data.u_total ?? 0);

        document.getElementById('ssgf-step').textContent = data.step ?? '--';
        document.getElementById('ssgf-cmicro').textContent = data.c_micro?.toFixed(4) ?? '--';
        document.getElementById('ssgf-spectral-gap').textContent = data.spectral_gap?.toFixed(4) ?? '--';

        const gateEl = document.getElementById('ssgf-gate');
        gateEl.textContent = data.gate_open ? 'OPEN' : 'CLOSED';
        gateEl.className = data.gate_open ? 'badge badge-green' : 'badge badge-red';

        document.getElementById('ssgf-tcbo-ph1').textContent = data.tcbo_p_h1?.toFixed(3) ?? '--';
        const tcboGate = document.getElementById('ssgf-tcbo-gate');
        tcboGate.textContent = data.tcbo_gate_open ? 'OPEN' : 'CLOSED';
        tcboGate.className = data.tcbo_gate_open ? 'badge badge-green' : 'badge badge-red';

        document.getElementById('ssgf-pgbo-u').textContent = data.pgbo_u_norm?.toFixed(4) ?? '--';
        document.getElementById('ssgf-pgbo-h').textContent = data.pgbo_h_frob?.toFixed(4) ?? '--';

        if (data.refusal) toast('L16 refusal triggered', 'warn');
    },

    _onAudio(d) {
        const data = d.data || d;
        const el = document.getElementById('ssgf-audio-map');
        if (el) el.textContent = JSON.stringify(data, null, 2);
    }
};
