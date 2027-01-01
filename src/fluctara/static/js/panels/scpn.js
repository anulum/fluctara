// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SCPN phase display

/**
 * Build the selectable layers once. Each frame reuses the same focus targets.
 * Positions run clockwise from the top. A needle points right at zero radians
 * and turns counterclockwise, accounting for the downward SVG y axis.
 * @param {SVGSVGElement} svg The diagram in the current panel.
 * @param {number} count Number of angles in a snapshot.
 * @returns {{count: number, update: (theta: number[]) => void}} A diagram for this layer count.
 */
function createPhaseRing(svg, count) {
    const turn = 2 * Math.PI;
    const colours = [
        '#818cf8', '#a78bfa', '#c084fc', '#e879f9', '#f472b6', '#fb7185', '#f87171', '#fb923c',
        '#fbbf24', '#facc15', '#a3e635', '#4ade80', '#2dd4bf', '#22d3ee', '#60a5fa', '#818cf8',
    ];
    const title = panelSvg('text', { class: 'phase-layer', y: -24 });
    const degrees = panelSvg('text', { class: 'phase-degrees', y: 9 });
    const radians = panelSvg('text', { class: 'phase-radians', y: 34 });
    const readout = panelSvg('g', { 'aria-hidden': true }, title, degrees, radians);
    const phases = new Array(count);
    let selected = 0;

    function display() {
        const phase = phases[selected];
        title.textContent = 'LAYER ' + (selected + 1);
        degrees.textContent = (phase * 360 / turn).toFixed(1) + '°';
        radians.textContent = phase.toFixed(4) + ' rad';
    }

    function select(index) {
        const previous = layers[selected].group;
        previous.setAttribute('aria-checked', 'false');
        previous.setAttribute('tabindex', '-1');
        selected = (index + count) % count;
        const active = layers[selected].group;
        active.setAttribute('aria-checked', 'true');
        active.setAttribute('tabindex', '0');
        active.focus();
        display();
    }

    const layers = Array.from({ length: count }, (_, i) => {
        const position = turn * i / count - Math.PI / 2;
        const x = Math.cos(position), y = Math.sin(position);
        const disk = panelSvg('circle', { class: 'phase-disk', fill: colours[i % colours.length] });
        const needle = panelSvg('line', { class: 'phase-needle' });
        const group = panelSvg('g', {
            role: 'radio', 'aria-checked': i === selected, tabindex: i === selected ? 0 : -1,
            transform: `translate(${116 * x} ${116 * y})`,
        }, panelSvg('circle', { class: 'phase-target', r: 19 }), disk, needle,
        panelSvg('text', { class: 'phase-label', x: 32 * x, y: 32 * y + 4 }, 'L' + (i + 1)));
        group.addEventListener('click', () => select(i));
        group.addEventListener('keydown', event => {
            const targets = {
                ArrowUp: i - 1, ArrowLeft: i - 1, ArrowDown: i + 1, ArrowRight: i + 1,
                Home: 0, End: count - 1, ' ': i, Enter: i,
            };
            if (!Object.hasOwn(targets, event.key)) return;
            event.preventDefault();
            select(targets[event.key]);
        });
        return { group, disk, needle };
    });
    svg.setAttribute('viewBox', '-170 -170 340 340');
    svg.setAttribute('role', 'radiogroup');
    svg.setAttribute('aria-label', 'Layer phase in degrees. Select a layer with the arrow keys.');
    svg.replaceChildren(panelSvg('circle', { class: 'phase-guide', r: 116 }),
        readout, ...layers.map(layer => layer.group));

    return {
        count,
        update(theta) {
            layers.forEach(({ group, disk, needle }, i) => {
                const phase = ((theta[i] % turn) + turn) % turn;
                phases[i] = phase;
                const radius = 8 + 6 * phase / turn;
                disk.setAttribute('r', radius.toFixed(1));
                needle.setAttribute('x2', ((radius - 2) * Math.cos(phase)).toFixed(2));
                needle.setAttribute('y2', (-(radius - 2) * Math.sin(phase)).toFixed(2));
                group.setAttribute('aria-label', `Layer ${i + 1}, ${(phase * 360 / turn).toFixed(1)} degrees`);
            });
            display();
        },
    };
}

window.scpnPanel = {
    _ws: null,
    _rGauge: null,
    _timeline: null,
    _initialized: false,

    activate() {
        if (!this._rGauge) {
            this._rGauge = createGauge(document.getElementById('scpn-r-gauge'), { label: 'R Global', size: 140, decimals: 3 });
        }
        const canvas = document.getElementById('scpn-timeline');
        if (!this._timeline && canvas) {
            this._timeline = createTimeline(canvas, { maxPoints: 200, lineColor: 'var(--accent-purple)', label: 'R_global' });
        }
        const panel = document.getElementById('panel-scpn');
        if (!this._status) {
            this._status = panelNode('p', 'text-sm spaced');
            this._status.setAttribute('role', 'status');
            panel.querySelector('.panel-header').append(this._status);
        }
        this._clearReadings();
        this._controls('Connecting to the simulation…', false);
        const socket = new FluctaraWS('/ws/scpn');
        this._ws = socket;
        const current = callback => data => {
            if (this._ws === socket) callback(data);
        };
        socket.on('connected', current(() => this._controls('Connected. Choose Init to start.', true)));
        socket.on('initialized', current(() => {
            this._clearReadings();
            this._initialized = true;
            this._controls('Initialised. Choose Step or Run to draw the phases.', true);
        }));
        socket.on('upde_snapshot', current(d => this._onSnapshot(d)));
        socket.on('audio_mapping', current(d => this._onAudio(d)));
        socket.on('sec_snapshot', current(d => this._onSEC(d)));
        socket.on('run_complete', current(d => this._controls(`Run complete. ${d.total_steps} steps.`, true)));
        socket.on('reset', current(() => {
            this._clearReadings();
            this._controls('Reset. Choose Init to start again.', true);
        }));
        socket.on('error', current(error => {
            const refused = ['membership_required', 'membership_unavailable',
                'scpn_engine_unavailable'].includes(error.code);
            if (refused) this.deactivate();
            this._controls(error.msg || 'Simulation unavailable.', !refused);
        }));
        socket.on('disconnected', current(() => {
            this._clearReadings();
            this._controls('Connection interrupted. Reconnecting…', false);
        }));
        socket.connect();
    },

    /** Ignore late frames and stop retries as soon as the view or access ends. */
    deactivate() {
        const socket = this._ws;
        this._ws = null;
        socket?.close();
        this._clearReadings();
    },

    /** Keep the server's explanation visible even after it closes the connection. */
    _controls(message, connected) {
        this._status.textContent = message;
        for (const button of document.querySelectorAll('#panel-scpn button[data-action]')) {
            button.disabled = !connected || (!this._initialized && button.dataset.action !== 'init');
        }
    },

    /** Discard all labels and chart values belonging to a previous simulation. */
    _clearReadings() {
        this._initialized = false;
        this._timeline?.clear();
        this._rGauge.el.classList.add('hidden');
        this._renderPhaseRing([]);
        for (const id of ['step-count', 'time', 'beat-hz', 'band', 'spatial', 'intensity',
            'sec-v', 'sec-dvdt', 'sec-coherence', 'theurgic']) {
            document.getElementById('scpn-' + id).textContent = '--';
        }
        document.getElementById('scpn-theurgic').className = 'badge';
    },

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
        this._rGauge.update(r, 1);
        this._rGauge.el.classList.remove('hidden');
        this._status.textContent = 'Showing the current simulation.';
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

    /** Retain the selected layer and keyboard focus between snapshots. */
    _renderPhaseRing(theta) {
        const svg = document.getElementById('scpn-phase-ring');
        if (!theta.length) {
            svg.replaceChildren();
            this._ring = null;
            return;
        }
        if (this._ring?.count !== theta.length) this._ring = createPhaseRing(svg, theta.length);
        this._ring.update(theta);
    }
};
