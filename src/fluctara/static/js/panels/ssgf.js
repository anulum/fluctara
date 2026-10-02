// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SSGF geometry controls

window.ssgfPanel = {
    _ws: null,
    _rGauge: null,
    _fiedlerGauge: null,
    _costTimeline: null,
    _connected: false,
    _initialized: false,
    _busy: false,
    _steps: 0,
    _bound: false,

    /** Bind controls once and open a fresh connection-owned geometry session. */
    activate() {
        if (!this._bound) {
            for (const action of ['init', 'step', 'audio', 'reset']) {
                document.getElementById(`ssgf-${action}-button`)
                    .addEventListener('click', () => this[action]());
            }
            this._bound = true;
        }
        if (!this._rGauge) this._rGauge = createGauge(document.getElementById('ssgf-r-gauge'), { label: 'R Global', size: 120 });
        if (!this._fiedlerGauge) this._fiedlerGauge = createGauge(document.getElementById('ssgf-fiedler-gauge'), { label: 'Fiedler', size: 120 });
        if (!this._costTimeline) {
            this._costTimeline = createTimeline(document.getElementById('ssgf-cost-timeline'), { maxPoints: 100, lineColor: 'var(--accent-amber)', label: 'U_total' });
        }
        this._clearView();
        this._connected = false;
        this._initialized = false;
        this._busy = false;
        this._updateControls('Connecting to geometry simulation...');
        const socket = new FluctaraWS('/ws/ssgf');
        const current = callback => data => {
            if (this._ws === socket) callback(data);
        };
        socket.on('connected', current(() => {
            this._connected = true;
            this._initialized = false;
            this._busy = false;
            this._clearView();
            this._updateControls('Connected. Initialise a new simulation.');
        }));
        socket.on('disconnected', current(() => {
            this._connected = false;
            this._initialized = false;
            this._busy = false;
            this._clearView();
            this._updateControls('Connection ended. Reconnecting starts a new simulation.');
        }));
        socket.on('initialized', current(data => {
            this._initialized = true;
            this._busy = false;
            this._clearView();
            this._rGauge.update(data.r_global, 1);
            document.getElementById('ssgf-step').textContent = data.step_count;
            this._updateControls('Initialised. Up to 200 outer steps per simulation.');
        }));
        socket.on('ssgf_step_log', current(data => this._onStepLog(data)));
        socket.on('step_complete', current(data => {
            this._busy = false;
            this._onAudio(data.audio_mapping);
            this._updateControls(this._steps === 200
                ? 'Simulation complete. Initialise again or reset to continue.'
                : `${data.steps} outer steps complete. ${200 - this._steps} steps remaining.`);
        }));
        socket.on('audio_mapping', current(data => {
            this._busy = false;
            this._onAudio(data);
            this._updateControls('Current simulation audio intent displayed.');
        }));
        socket.on('reset', current(() => {
            this._initialized = false;
            this._busy = false;
            this._clearView();
            this._updateControls('Reset. Initialise a new simulation.');
        }));
        socket.on('error', current(data => {
            this._busy = false;
            this._updateControls(data.msg);
            toast(data.msg, 'warn');
        }));
        this._ws = socket;
        socket.connect();
    },

    /** Detach the current connection before closing it and cancelling retries. */
    deactivate() {
        const socket = this._ws;
        this._ws = null;
        if (socket) socket.close();
        this._connected = false;
        this._initialized = false;
        this._busy = false;
    },

    /**
     * Reflect connection, initialisation, pending work and remaining allowance.
     * @param {string} message Authored status announced by the live region.
     */
    _updateControls(message) {
        document.getElementById('ssgf-status').textContent = message;
        const unavailable = !this._connected || this._busy;
        document.getElementById('ssgf-init-button').disabled = unavailable;
        document.getElementById('ssgf-reset-button').disabled = unavailable;
        document.getElementById('ssgf-step-button').disabled = unavailable || !this._initialized || this._steps === 200;
        document.getElementById('ssgf-audio-button').disabled = unavailable || !this._initialized;
        document.getElementById('ssgf-outer').disabled = unavailable || !this._initialized;
    },

    /**
     * Send one command through the actual open transport and mark pending work.
     * @param {object} command Documented SSGF action and bounded parameters.
     * @param {string} message Pending status displayed while awaiting a frame.
     */
    _request(command, message) {
        this._busy = true;
        this._updateControls(message);
        if (!this._ws || !this._ws.send(command)) {
            this._busy = false;
            this._updateControls('Connection unavailable. Wait for reconnection.');
        }
    },

    /** Initialise the canonical sixteen-layer model on the current connection. */
    init() { this._request({ action: 'init', n: 16 }, 'Initialising simulation...'); },

    /** Validate visible integer/session limits before requesting native work. */
    step() {
        const input = document.getElementById('ssgf-outer');
        const count = Number(input.value);
        if (!input.reportValidity() || !Number.isInteger(count) || count < 1 || count > 100) {
            this._updateControls('Choose a whole number of outer steps from 1 to 100.');
            return;
        }
        if (this._steps + count > 200) {
            this._updateControls(`Only ${200 - this._steps} steps remain. Choose fewer steps or initialise again.`);
            return;
        }
        this._request({ action: 'step', n_outer: count }, 'Advancing simulation...');
    },

    /** Read the current model's native audio intent without advancing it. */
    audio() { this._request({ action: 'audio' }, 'Reading audio intent...'); },
    /** Discard the connection's geometry; the reply clears its visible results. */
    reset() { this._request({ action: 'reset' }, 'Resetting simulation...'); },

    /** Clear results, gates and allowance when no previous session remains. */
    _clearView() {
        this._steps = 0;
        this._rGauge.update(0, 1);
        this._fiedlerGauge.update(0, 1);
        this._costTimeline.clear();
        for (const id of ['step', 'cmicro', 'spectral-gap', 'tcbo-ph1', 'pgbo-u', 'pgbo-h', 'audio-map']) {
            document.getElementById(`ssgf-${id}`).textContent = '--';
        }
        for (const id of ['gate', 'tcbo-gate']) {
            const element = document.getElementById(`ssgf-${id}`);
            element.textContent = 'CLOSED';
            element.className = 'badge badge-red';
        }
    },

    /**
     * Render a real projected native log and count its completed outer cycle.
     * @param {object} data Twelve-field log with zero-based native step index.
     */
    _onStepLog(data) {
        this._steps = data.step + 1;
        this._rGauge.update(data.r_global, 1);
        this._fiedlerGauge.update(data.fiedler_value, 1);
        this._costTimeline.push(data.u_total);
        document.getElementById('ssgf-step').textContent = data.step;
        document.getElementById('ssgf-cmicro').textContent = data.c_micro.toFixed(4);
        document.getElementById('ssgf-spectral-gap').textContent = data.spectral_gap.toFixed(4);
        for (const [id, open] of [['gate', data.gate_open], ['tcbo-gate', data.tcbo_gate_open]]) {
            const element = document.getElementById(`ssgf-${id}`);
            element.textContent = open ? 'OPEN' : 'CLOSED';
            element.className = open ? 'badge badge-green' : 'badge badge-red';
        }
        document.getElementById('ssgf-tcbo-ph1').textContent = data.tcbo_p_h1.toFixed(3);
        document.getElementById('ssgf-pgbo-u').textContent = data.pgbo_u_norm.toFixed(4);
        document.getElementById('ssgf-pgbo-h').textContent = data.pgbo_h_frob.toFixed(4);
        if (data.refusal) toast('L16 model refusal triggered', 'warn');
    },

    /**
     * Preserve all native intent fields in the readable, copyable mapping.
     * @param {object} data Seventeen native fields, with Hz and degree units.
     */
    _onAudio(data) {
        document.getElementById('ssgf-audio-map').textContent = JSON.stringify(data, null, 2);
    }
};
