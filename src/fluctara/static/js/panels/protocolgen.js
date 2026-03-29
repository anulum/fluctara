window.protocolgenPanel = {
    async activate() { await this.loadGoals(); await this.listBlueprints(); },
    deactivate() {},

    async loadGoals() {
        try {
            const d = await api.get('/api/v1/protocolgen/goals');
            const el = document.getElementById('pg-goals');
            if (!d.goals.length) { el.innerHTML = '<p class="text-muted">No goals available</p>'; return; }
            el.innerHTML = d.goals.map(g =>
                `<button class="btn btn-sm" onclick="protocolgenPanel.selectGoal('${g.goal}')">${g.goal}</button>`
            ).join(' ');
        } catch (e) { toast(e.message, 'error'); }
    },

    selectGoal(goal) {
        this._selectedGoal = goal;
        document.querySelectorAll('#pg-goals .btn').forEach(b => b.classList.remove('btn-active'));
        document.querySelectorAll('#pg-goals .btn').forEach(b => {
            if (b.textContent === goal) b.classList.add('btn-active');
        });
    },

    async generateBlueprint() {
        const user_id = document.getElementById('pg-user').value.trim();
        const goal = this._selectedGoal;
        const duration_seconds = parseInt(document.getElementById('pg-duration').value) || 600;
        if (!user_id || !goal) { toast('Select a goal and enter user ID', 'warn'); return; }
        try {
            const bp = await api.post('/api/v1/protocolgen/blueprints', { user_id, goal, duration_seconds });
            toast('Blueprint generated', 'success');
            this._renderBlueprint(bp);
            await this.listBlueprints();
        } catch (e) { toast(e.message, 'error'); }
    },

    _renderBlueprint(bp) {
        const el = document.getElementById('pg-blueprint');
        const stages = bp.stages || [];
        el.innerHTML = `<div class="card"><h4>${bp.goal}</h4>
            <div class="text-sm text-muted">${bp.total_duration_seconds}s &middot; ${stages.length} stages</div>
            ${stages.map(s => `<div style="padding:4px 0;border-bottom:1px solid var(--border)">
                <div class="flex-between"><span class="badge">${s.stage}</span><span class="mono text-sm">${s.target_hz?.toFixed(1) || '--'} Hz</span></div>
                <div class="text-sm text-muted">${s.duration_seconds}s</div>
            </div>`).join('')}
        </div>`;
    },

    async listBlueprints() {
        const uid = document.getElementById('pg-user').value.trim() || 'default';
        try {
            const d = await api.get(`/api/v1/protocolgen/blueprints?user_id=${uid}`);
            const el = document.getElementById('pg-list');
            const bps = d.blueprints || [];
            if (!bps.length) { el.innerHTML = '<p class="text-muted">No blueprints</p>'; return; }
            el.innerHTML = bps.map(bp => `<div class="card" onclick="protocolgenPanel._renderBlueprint(${JSON.stringify(bp).replace(/"/g, '&quot;')})" style="cursor:pointer">
                <div class="flex-between"><h4>${bp.goal}</h4><span class="mono text-sm">${bp.total_duration_seconds}s</span></div>
                <div class="text-sm text-muted">${(bp.stages || []).length} stages</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    }
};
