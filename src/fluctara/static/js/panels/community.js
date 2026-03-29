window.communityPanel = {
    async activate() {
        await Promise.all([this.browseMarketplace(), this.loadActiveSessions(), this.loadChallenges()]);
    },
    deactivate() {},

    async browseMarketplace() {
        try {
            const d = await api.post('/api/v1/community/marketplace/browse', { limit: 10 });
            const el = document.getElementById('cm-marketplace');
            if (!d.protocols?.length) { el.innerHTML = '<p class="text-muted">No protocols</p>'; return; }
            el.innerHTML = d.protocols.map(p => `<div class="card">
                <div class="flex-between"><h4>${p.name}</h4><span class="badge badge-blue">${p.goal}</span></div>
                <p class="text-sm text-muted">${p.description || ''}</p>
                <div class="text-sm" style="margin-top:4px"><span class="mono">${p.parameters?.beat_hz ?? ''} Hz</span> &middot; ${p.parameters?.duration_min ?? ''} min &middot; &#9733; ${p.rating ?? '--'}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadActiveSessions() {
        try {
            const d = await api.get('/api/v1/community/sessions/active');
            const el = document.getElementById('cm-sessions');
            if (!d.sessions?.length) { el.innerHTML = '<p class="text-muted">No active sessions</p>'; return; }
            el.innerHTML = d.sessions.map(s => `<div class="card">
                <div class="flex-between"><h4>${s.title}</h4><span class="badge badge-green">${(s.participants || []).length} joined</span></div>
                <div class="text-sm text-muted">${s.mode || ''} &middot; Host: ${s.host_name || '--'}</div>
                <button class="btn btn-sm btn-primary" style="margin-top:6px" onclick="communityPanel.joinSession('${s.session_id}')">Join</button>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadChallenges() {
        try {
            const d = await api.get('/api/v1/community/challenges/active');
            const el = document.getElementById('cm-challenges');
            if (!d.challenges?.length) { el.innerHTML = '<p class="text-muted">No challenges</p>'; return; }
            el.innerHTML = d.challenges.map(c => `<div class="card">
                <div class="flex-between"><h4>${c.title}</h4><span class="badge">${c.challenge_type}</span></div>
                <p class="text-sm text-muted">${c.description || ''}</p>
                <div class="flex-between" style="margin-top:6px">
                    <span class="text-sm text-muted">${Object.keys(c.participants || {}).length} participants</span>
                    <button class="btn btn-sm btn-primary" onclick="communityPanel.joinChallenge('${c.challenge_id}')">Join</button>
                </div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createProfile() {
        const display_name = document.getElementById('cm-display-name').value.trim();
        if (!display_name) { toast('Display name required', 'warn'); return; }
        try {
            await api.post('/api/v1/community/profiles', { user_id: 'demo_user', display_name });
            toast('Profile created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async joinSession(id) {
        try {
            await api.post(`/api/v1/community/sessions/${id}/join`, { user_id: 'demo_user' });
            toast('Joined session', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async joinChallenge(id) {
        try {
            await api.post(`/api/v1/community/challenges/${id}/join`, { user_id: 'demo_user' });
            toast('Joined challenge', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
