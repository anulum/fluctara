window.dashboardPanel = {
    _interval: null,

    activate() {
        this.refresh();
        this._interval = setInterval(() => this.refresh(), 5000);
    },

    deactivate() {
        if (this._interval) { clearInterval(this._interval); this._interval = null; }
    },

    async refresh() {
        const el = document.getElementById('panel-dashboard');
        if (!el) return;

        const [health, entrainment, evsSnap, scpnState, ssgfState, loopStatus, devStatus] = await Promise.allSettled([
            api.get('/health'),
            api.get('/api/v1/entrainment/snapshot'),
            api.get('/api/v1/evs/snapshot'),
            api.get('/api/v1/scpn/state'),
            api.get('/api/v1/ssgf/state'),
            api.get('/api/v1/closedloop/status'),
            api.get('/api/v1/devices/status'),
        ]);

        const v = health.status === 'fulfilled' ? health.value : null;
        const ent = entrainment.status === 'fulfilled' ? entrainment.value : null;
        const evs = evsSnap.status === 'fulfilled' ? evsSnap.value : null;
        const scpn = scpnState.status === 'fulfilled' ? scpnState.value : null;
        const ssgf = ssgfState.status === 'fulfilled' ? ssgfState.value : null;
        const loop = loopStatus.status === 'fulfilled' ? loopStatus.value : null;
        const devs = devStatus.status === 'fulfilled' ? devStatus.value : null;

        const evsScore = evs?.snapshot?.evs_score ?? '--';
        const rGlobal = scpn?.r_global ?? ssgf?.r_global ?? '--';
        const entState = ent?.state ?? 'idle';
        const devCount = devs?.connections ? Object.keys(devs.connections).length : 0;
        const loopRunning = loop?.running ?? false;
        const adaptations = loop?.adaptation_count ?? 0;

        el.querySelector('#dash-version').textContent = v ? `v${v.version}` : 'offline';
        el.querySelector('#dash-status-dot').className = v ? 'status-dot' : 'status-dot offline';

        el.querySelector('#dash-evs').textContent = typeof evsScore === 'number' ? evsScore.toFixed(0) : evsScore;
        el.querySelector('#dash-rglobal').textContent = typeof rGlobal === 'number' ? rGlobal.toFixed(3) : rGlobal;
        el.querySelector('#dash-entrainment').textContent = entState;
        el.querySelector('#dash-devices').textContent = devCount;
        el.querySelector('#dash-loop').textContent = loopRunning ? `Active (${adaptations})` : 'Inactive';
        el.querySelector('#dash-scpn-steps').textContent = scpn?.step_count ?? '--';
        el.querySelector('#dash-ssgf-steps').textContent = ssgf?.step_count ?? '--';
    }
};
