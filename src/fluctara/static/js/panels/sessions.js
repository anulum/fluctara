window.sessionsPanel = {
    async activate() { await this.refresh(); },
    deactivate() {},

    async refresh() {
        try {
            const sessions = await api.get('/api/v1/sessions?limit=50');
            this._render(Array.isArray(sessions) ? sessions : sessions.sessions || []);
        } catch (e) { toast(e.message, 'error'); }
    },

    _render(sessions) {
        const el = document.getElementById('sessions-list');
        if (!sessions.length) { el.innerHTML = '<p class="text-muted">No sessions recorded yet</p>'; return; }
        el.innerHTML = `<table>
            <thead><tr><th>ID</th><th>Protocol</th><th>Duration</th><th>EVS Grade</th><th>EVS Avg</th><th>Created</th><th></th></tr></thead>
            <tbody>${sessions.map(s => `<tr>
                <td class="mono text-sm">${(s.id || '').substring(0, 8)}</td>
                <td>${s.protocol_id || '--'}</td>
                <td class="mono">${s.duration_s ? s.duration_s.toFixed(0) + 's' : '--'}</td>
                <td>${s.evs_grade ? `<span class="badge badge-${s.evs_grade <= 'B' ? 'green' : s.evs_grade <= 'C' ? 'amber' : 'red'}">${s.evs_grade}</span>` : '--'}</td>
                <td class="mono">${s.evs_avg?.toFixed(1) ?? '--'}</td>
                <td class="text-sm">${s.created_at ? new Date(s.created_at).toLocaleString() : '--'}</td>
                <td><button class="btn btn-sm btn-danger" onclick="sessionsPanel.del('${s.id}')">Del</button></td>
            </tr>`).join('')}</tbody>
        </table>`;
    },

    async del(id) {
        try {
            await api.del(`/api/v1/sessions/${id}`);
            toast('Session deleted', 'info');
            await this.refresh();
        } catch (e) { toast(e.message, 'error'); }
    }
};
