window.gamificationPanel = {
    async activate() {
        await Promise.all([this.loadProgress(), this.loadAchievements(), this.loadLeaderboard(), this.loadChallenges()]);
    },
    deactivate() {},

    async loadProgress() {
        try {
            const d = await api.get('/api/v1/gamification/progress/demo_user');
            document.getElementById('gm-level').textContent = d.level ?? '--';
            document.getElementById('gm-streak').textContent = d.current_streak ?? 0;
            document.getElementById('gm-coins').textContent = d.wellness_coins ?? 0;
            const pct = d.total_xp ? Math.min(100, (d.current_xp / Math.max(d.total_xp, 1)) * 100) : 0;
            document.getElementById('gm-xp-fill').style.width = `${pct}%`;
            document.getElementById('gm-xp-label').textContent = `${d.current_xp ?? 0} / ${d.total_xp ?? 0} XP (Level ${d.level ?? 1})`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadAchievements() {
        try {
            const d = await api.get('/api/v1/gamification/achievements/user/demo_user');
            document.getElementById('gm-achievements').innerHTML =
                d.achievements.map(a => `<div class="card" style="text-align:center">
                    <div style="font-size:2rem">${a.icon ?? '🏅'}</div>
                    <div class="text-sm">${a.name}</div>
                    <div class="text-sm text-muted">${a.description}</div>
                    <span class="badge ${a.earned ? 'badge-green' : ''}">${a.earned ? 'Earned' : 'Locked'}</span>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadLeaderboard() {
        try {
            const d = await api.get('/api/v1/gamification/leaderboard/global?limit=10');
            const entries = d.leaderboard || [];
            document.getElementById('gm-leaderboard').innerHTML = entries.length
                ? entries.map((e, i) => `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span class="mono text-sm">${i + 1}. ${e.user_id}</span>
                    <span class="badge badge-blue">${e.total_xp ?? 0} XP</span>
                </div>`).join('')
                : '<p class="text-muted">No entries yet</p>';
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadChallenges() {
        try {
            const d = await api.get('/api/v1/gamification/challenges/templates');
            const challenges = d.templates || d.challenges || [];
            document.getElementById('gm-challenges').innerHTML = challenges.length
                ? challenges.map(c => {
                    const goalSummary = Object.entries(c.goal || {}).map(([k, v]) => `${k}: ${v}`).join(', ');
                    return `<div class="card" style="margin-bottom:var(--space-sm)">
                        <div class="flex-between">
                            <span class="text-sm">${c.name}</span>
                            <span class="badge badge-blue">${c.xp_reward ?? 0} XP</span>
                        </div>
                        <div class="text-sm text-muted">${c.description}</div>
                        <div class="text-sm" style="margin-top:4px">Goal: ${goalSummary || '--'}</div>
                    </div>`;
                }).join('')
                : '<p class="text-muted">No challenges</p>';
        } catch (e) { toast(e.message, 'error'); }
    },

    async addXP() {
        const amount = parseInt(document.getElementById('gm-xp-amount').value, 10);
        if (!amount || amount <= 0) { toast('Enter a positive XP amount', 'warn'); return; }
        try {
            await api.post('/api/v1/gamification/xp/add', { user_id: 'demo_user', amount });
            toast(`+${amount} XP added`, 'success');
            await this.loadProgress();
        } catch (e) { toast(e.message, 'error'); }
    }
};
