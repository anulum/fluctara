window.entrainmentPanel = {
    _ws: null,
    _selectedProtocol: null,
    _running: false,
    _tickInterval: null,

    async activate() {
        await this._loadProtocols();
        this._ws = new FluctaraWS('/ws/entrainment').connect();
        this._ws.on('started', (d) => this._onStarted(d));
        this._ws.on('phase_update', (d) => this._onUpdate(d));
        this._ws.on('paused', () => this._setState('paused'));
        this._ws.on('resumed', () => this._setState('running'));
        this._ws.on('stopped', () => this._onStopped());
    },

    deactivate() {
        if (this._ws) this._ws.close();
        if (this._tickInterval) clearInterval(this._tickInterval);
    },

    async _loadProtocols() {
        try {
            const data = await api.get('/api/v1/entrainment/protocols');
            const grid = document.getElementById('ent-protocol-grid');
            grid.innerHTML = '';
            (data.protocols || data).forEach(p => {
                const card = document.createElement('div');
                card.className = 'protocol-card';
                card.innerHTML = `
                    <h3>${p.name}</h3>
                    <div class="meta">${p.category} &middot; ${p.phases} phases &middot; ${Math.round(p.duration_s / 60)}m</div>
                `;
                card.onclick = () => {
                    grid.querySelectorAll('.protocol-card').forEach(c => c.classList.remove('selected'));
                    card.classList.add('selected');
                    this._selectedProtocol = p.id;
                    document.getElementById('ent-start-btn').disabled = false;
                };
                grid.appendChild(card);
            });
        } catch (e) {
            toast('Failed to load protocols', 'error');
        }
    },

    start() {
        if (!this._selectedProtocol) return;
        this._ws.send({ action: 'start', protocol_id: this._selectedProtocol });
    },

    pause() { this._ws.send({ action: 'pause' }); },
    resume() { this._ws.send({ action: 'resume' }); },

    stop() {
        this._ws.send({ action: 'stop' });
        if (this._tickInterval) { clearInterval(this._tickInterval); this._tickInterval = null; }
    },

    _onStarted(d) {
        this._running = true;
        this._setState('running');
        document.getElementById('ent-name').textContent = d.name || d.protocol_id;
        this._tickInterval = setInterval(() => {
            this._ws.send({ action: 'tick', dt_s: 0.5 });
        }, 500);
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
        this._running = false;
        this._setState('idle');
        if (this._tickInterval) { clearInterval(this._tickInterval); this._tickInterval = null; }
        document.getElementById('ent-progress-fill').style.width = '0%';
        document.getElementById('ent-progress-text').textContent = '0%';
        toast('Session stopped', 'info');
    },

    _setState(state) {
        const start = document.getElementById('ent-start-btn');
        const pause = document.getElementById('ent-pause-btn');
        const resume = document.getElementById('ent-resume-btn');
        const stop = document.getElementById('ent-stop-btn');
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
