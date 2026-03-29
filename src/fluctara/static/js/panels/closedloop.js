window.closedloopPanel = {
    _ws: null,

    activate() {
        this._ws = new FluctaraWS('/ws/closedloop').connect();
        this._ws.on('started', () => { toast('Closed-loop started', 'success'); this._refreshStatus(); });
        this._ws.on('stopped', () => { toast('Closed-loop stopped', 'info'); this._refreshStatus(); });
        this._ws.on('status', (d) => this._renderStatus(d));
        this._ws.on('history', (d) => this._renderHistory(d.events || []));
        this._refreshStatus();
    },

    deactivate() { if (this._ws) this._ws.close(); },

    start() { this._ws.send({ action: 'start' }); },
    stop() { this._ws.send({ action: 'stop' }); },

    _refreshStatus() {
        this._ws.send({ action: 'status' });
        this._ws.send({ action: 'history', n: 20 });
    },

    _renderStatus(d) {
        const running = d.running ?? false;
        document.getElementById('cl-running').textContent = running ? 'ACTIVE' : 'INACTIVE';
        document.getElementById('cl-running').className = running ? 'badge badge-green' : 'badge badge-red';
        document.getElementById('cl-adaptations').textContent = d.adaptation_count ?? 0;
        document.getElementById('cl-evs').textContent = d.has_evs ? 'Yes' : 'No';
        document.getElementById('cl-bio').textContent = d.has_bio ? 'Yes' : 'No';
        document.getElementById('cl-loop').textContent = d.has_loop ? 'Yes' : 'No';

        document.getElementById('cl-start-btn').classList.toggle('hidden', running);
        document.getElementById('cl-stop-btn').classList.toggle('hidden', !running);
    },

    _renderHistory(events) {
        const el = document.getElementById('cl-history');
        if (!events.length) { el.innerHTML = '<p class="text-muted">No adaptation events yet</p>'; return; }
        el.innerHTML = '<div class="event-log">' + events.map(ev => {
            const ts = ev.timestamp ? new Date(ev.timestamp * 1000).toLocaleTimeString() : '--';
            return `<div class="entry">
                <span class="ts">${ts}</span>
                <span>EVS: ${ev.evs_score?.toFixed(1) ?? '--'}</span>
                <span>${ev.action || '--'}</span>
            </div>`;
        }).join('') + '</div>';
    }
};
