// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Entrainment protocol selection and session controls

window.entrainmentPanel = {
    _ws: null,
    _selectedProtocol: null,
    _connected: false,
    _tickInterval: null,

    /** Bind the session to one panel visit. Ignore results from a previous connection. */
    activate() {
        const socket = new FluctaraWS('/ws/entrainment');
        this._ws = socket;
        this._selectedProtocol = null;
        this._connected = false;
        this._setState('idle');
        const current = callback => data => {
            if (socket === this._ws) callback(data);
        };
        socket.on('connected', current(() => {
            this._connected = true;
            this._setState('idle');
        }));
        socket.on('disconnected', current(() => {
            this._connected = false;
            this._setState('idle');
            document.getElementById('ent-state-badge').textContent = 'Disconnected';
        }));
        socket.on('started', current(d => this._onStarted(d)));
        socket.on('phase_update', current(d => this._onUpdate(d)));
        socket.on('paused', current(() => this._setState('paused')));
        socket.on('resumed', current(() => this._setState('running')));
        socket.on('stopped', current(() => this._onStopped()));
        socket.on('error', current(d => {
            this._setState('idle');
            toast(d.msg, 'error');
        }));
        socket.connect();
        return this._loadProtocols(socket);
    },

    /** Release the session socket and its timer on navigation. */
    deactivate() {
        this._ws.close();
        this._ws = null;
        this._stopClock();
    },

    /** A session can be started only after both a selection and a connection. */
    async _loadProtocols(socket) {
        const grid = document.getElementById('ent-protocol-grid');
        grid.replaceChildren();
        try {
            const { protocols } = await api.get('/api/v1/entrainment/protocols');
            if (this._ws !== socket) return;
            grid.replaceChildren(...protocols.map(p => {
                const card = panelButton('protocol-card panel-choice', () => {
                    this._selectedProtocol = p.id;
                    for (const other of grid.children) {
                        other.classList.toggle('selected', other === card);
                        other.setAttribute('aria-pressed', String(other === card));
                    }
                    document.getElementById('ent-start-btn').disabled = !this._connected;
                }, panelNode('span', 'choice-title', p.name),
                panelNode('span', 'meta', `${p.category} · ${p.phases} phases · ${Math.round(p.duration_s / 60)}m`));
                card.setAttribute('aria-pressed', 'false');
                return card;
            }));
        } catch (error) {
            if (this._ws !== socket) return;
            grid.textContent = error.status === 503
                ? 'The native protocol engine is unavailable.'
                : 'Could not load protocols.';
        }
    },

    /** Clear the tick source for the current visit. */
    _stopClock() {
        clearInterval(this._tickInterval);
        this._tickInterval = null;
    },

    start() {
        document.getElementById('ent-start-btn').disabled = true;
        for (const card of document.querySelectorAll('#ent-protocol-grid button')) card.disabled = true;
        this._ws.send({ action: 'start', protocol_id: this._selectedProtocol });
    },

    pause() { this._ws.send({ action: 'pause' }); },
    resume() { this._ws.send({ action: 'resume' }); },

    stop() {
        this._ws.send({ action: 'stop' });
        this._stopClock();
    },

    _onStarted(d) {
        this._setState('running');
        document.getElementById('ent-name').textContent = d.name || d.protocol_id;
        toast('Session started', 'success');
    },

    _onUpdate(d) {
        const progress = d.progress ?? 0;
        document.getElementById('ent-progress-fill').style.width = `${(progress * 100).toFixed(1)}%`;
        document.getElementById('ent-progress-text').textContent = `${(progress * 100).toFixed(1)}%`;
        document.getElementById('ent-phase-name').textContent = d.phase_name || d.state || '--';
        if (d.snapshot) {
            const snap = d.snapshot;
            document.getElementById('ent-beat-hz').textContent = snap.beat_hz?.toFixed(1) ?? '--';
            document.getElementById('ent-carrier').textContent = snap.carrier_hz?.toFixed(0) ?? '--';
        }
    },

    _onStopped() {
        this._setState('idle');
        toast('Session stopped', 'info');
    },

    /** A paused, stopped or disconnected session has no timer. */
    _setState(state) {
        this._stopClock();
        if (state === 'running') {
            const socket = this._ws;
            this._tickInterval = setInterval(() => socket.send({ action: 'tick', dt_s: 0.5 }), 500);
        }
        if (state === 'idle') {
            document.getElementById('ent-progress-fill').style.width = '0%';
            document.getElementById('ent-progress-text').textContent = '0%';
            for (const id of ['ent-name', 'ent-phase-name', 'ent-beat-hz', 'ent-carrier']) {
                document.getElementById(id).textContent = '--';
            }
        }
        for (const card of document.querySelectorAll('#ent-protocol-grid button')) {
            card.disabled = state !== 'idle';
        }
        const start = document.getElementById('ent-start-btn');
        const pause = document.getElementById('ent-pause-btn');
        const resume = document.getElementById('ent-resume-btn');
        const stop = document.getElementById('ent-stop-btn');
        start.disabled = !this._connected || !this._selectedProtocol;
        start.classList.toggle('hidden', state !== 'idle');
        pause.classList.toggle('hidden', state !== 'running');
        resume.classList.toggle('hidden', state !== 'paused');
        stop.classList.toggle('hidden', state === 'idle');
        document.getElementById('ent-state-badge').textContent = state;
    },

    // ── WASM preview: generate a short binaural sample in-browser ──
    async previewBinaural() {
        const carrier = parseFloat(document.getElementById('ent-preview-carrier')?.value || '220');
        const beat = parseFloat(document.getElementById('ent-preview-beat')?.value || '10');
        const dur = 3; // 3-second preview
        const wasmOk = window.fluctaraWasm && await window.fluctaraWasm.ready();
        if (!wasmOk) { toast('WASM not available — use full session instead', 'warn'); return; }
        const sr = window.fluctaraWasm.sampleRate();
        const samples = await window.fluctaraWasm.generateBinaural(carrier, beat, 0.5, sr * dur);
        if (!samples) { toast('WASM generation failed', 'error'); return; }
        // Play via Web Audio API
        const ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: sr });
        const buf = ctx.createBuffer(2, sr * dur, sr);
        for (let ch = 0; ch < 2; ch++) {
            const chan = buf.getChannelData(ch);
            for (let i = 0; i < chan.length; i++) chan[i] = samples[i * 2 + ch];
        }
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.connect(ctx.destination);
        src.start();
        toast(`Preview: ${carrier} Hz carrier, ${beat} Hz beat (WASM)`, 'success');
    }
};
