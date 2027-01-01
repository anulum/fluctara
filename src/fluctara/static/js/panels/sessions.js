// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Session history and deletion

window.sessionsPanel = {
    async activate() { await this.refresh(); },
    deactivate() {},

    async refresh() {
        try {
            const sessions = await api.get('/api/v1/sessions?limit=50');
            this._render(Array.isArray(sessions) ? sessions : sessions.sessions || []);
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Keep a record's full identifier in the action, even when its label is shortened. */
    _render(sessions) {
        const el = document.getElementById('sessions-list');
        if (!sessions.length) {
            replacePanelList(el, [], 'No sessions recorded yet');
            return;
        }
        const rows = sessions.map(s => {
            const grade = s.evs_grade;
            const colour = grade <= 'B' ? 'green' : grade <= 'C' ? 'amber' : 'red';
            const remove = panelButton('btn btn-sm btn-danger', () => this.del(s.id), 'Delete');
            remove.setAttribute('aria-label', `Delete session ${s.id}`);
            return panelNode('tr', '',
                panelNode('td', 'mono text-sm', s.id.slice(0, 8)),
                panelNode('td', '', s.protocol_id || '--'),
                panelNode('td', 'mono', `${s.duration_s.toFixed(0)}s`),
                panelNode('td', '', grade ? panelNode('span', `badge badge-${colour}`, grade) : '--'),
                panelNode('td', 'mono', s.evs_avg?.toFixed(1) ?? '--'),
                panelNode('td', 'text-sm', new Date(s.created_at).toLocaleString()),
                panelNode('td', '', remove));
        });
        const headers = ['ID', 'Protocol', 'Duration', 'EVS Grade', 'EVS Avg', 'Created', 'Actions'];
        el.replaceChildren(panelTable(headers, rows));
    },

    /** Allow cancelling a destructive action before any request is made. */
    async del(id) {
        if (!window.confirm(`Delete session ${id}? This cannot be undone.`)) return;
        try {
            await api.del(`/api/v1/sessions/${encodeURIComponent(id)}`);
            toast('Session deleted', 'info');
            await this.refresh();
        } catch (e) { toast(e.message, 'error'); }
    }
};
