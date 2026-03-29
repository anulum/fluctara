window.federatedPanel = {
    async activate() {
        await Promise.all([this.loadExperiments(), this.loadParticipants()]);
    },
    deactivate() {},

    async loadExperiments() {
        try {
            const d = await api.get('/api/v1/federated/experiments');
            const el = document.getElementById('fl-experiments');
            const exps = d.experiments || [];
            if (!exps.length) { el.innerHTML = '<p class="text-muted">No experiments</p>'; return; }
            el.innerHTML = exps.map(e => `<div class="card">
                <div class="flex-between"><h4>${e.name}</h4><span class="badge badge-blue">${e.status}</span></div>
                <div class="text-sm text-muted">${e.model_type || 'federated_avg'} &middot; ${e.rounds_completed || 0}/${e.total_rounds || '?'} rounds</div>
                <div class="flex-between" style="margin-top:4px">
                    <span class="text-sm">${e.participant_count || 0} participants</span>
                    <button class="btn btn-sm" onclick="federatedPanel.startRound('${e.id}')">Start Round</button>
                </div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadParticipants() {
        try {
            const d = await api.get('/api/v1/federated/participants');
            const el = document.getElementById('fl-participants');
            const parts = d.participants || [];
            if (!parts.length) { el.innerHTML = '<p class="text-muted">No participants</p>'; return; }
            el.innerHTML = parts.map(p => `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                <span class="mono text-sm">${p.node_id}</span>
                <span class="badge ${p.active ? 'badge-green' : 'badge-red'}">${p.active ? 'active' : 'offline'}</span>
            </div>`).join('');
            this._renderPrivacy(d);
        } catch (e) { toast(e.message, 'error'); }
    },

    _renderPrivacy(d) {
        const el = document.getElementById('fl-privacy');
        const spent = d.epsilon_spent || 0;
        const budget = d.epsilon_budget || 10;
        const remaining = Math.max(0, budget - spent);
        const pct = Math.min(100, (spent / budget) * 100);
        const color = pct > 80 ? 'var(--danger)' : pct > 50 ? 'var(--warning)' : 'var(--success)';
        el.innerHTML = `<div class="card">
            <h4>Privacy Budget (\u03B5)</h4>
            <div class="flex-between" style="margin-top:4px">
                <span class="text-sm">Spent: <span class="mono">${spent.toFixed(2)}</span></span>
                <span class="text-sm">Remaining: <span class="mono">${remaining.toFixed(2)}</span></span>
            </div>
            <div class="progress-bar" style="margin-top:4px"><div class="fill" style="width:${pct}%;background:${color}"></div></div>
        </div>`;
    },

    async createExperiment() {
        try {
            await api.post('/api/v1/federated/experiments', { name: 'New Experiment', model_type: 'federated_avg', total_rounds: 10 });
            toast('Experiment created', 'success');
            await this.loadExperiments();
        } catch (e) { toast(e.message, 'error'); }
    },

    async startRound(id) {
        try {
            const d = await api.post(`/api/v1/federated/experiments/${id}/rounds`, {});
            toast(`Round ${d.round || '?'} started`, 'success');
            await this.loadExperiments();
        } catch (e) { toast(e.message, 'error'); }
    }
};
