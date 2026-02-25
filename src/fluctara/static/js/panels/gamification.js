window.gamificationPanel = {
    async activate() {
        await Promise.all([this.loadProgress(), this.loadAchievements(), this.loadLeaderboard()]);
        await Promise.all([this.loadSkillTrees(), this.loadChallenges()]);
    },
    deactivate() {},

    async loadProgress() {
        try {
            const d = await api.get('/api/v1/gamification/progress/demo_user');
            const pct = Math.round(((d.xp - d.xp_current_level) / (d.xp_next_level - d.xp_current_level)) * 100);
            document.getElementById('gm-progress').innerHTML = `
                <div class="flex-between"><span>Level <strong>${d.level}</strong></span>
                    <span class="badge badge-blue">${d.xp} XP</span></div>
                <div style="background:var(--border);border-radius:4px;height:8px;margin:var(--space-sm) 0">
                    <div style="background:var(--primary);width:${pct}%;height:100%;border-radius:4px"></div></div>
                <div class="flex-between text-sm text-muted">
                    <span>${d.xp_current_level} XP</span><span>${d.xp_next_level} XP</span></div>
                <div class="text-sm" style="margin-top:4px">Streak: <span class="mono">${d.streak_days ?? 0} days</span></div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadAchievements() {
        try {
            const d = await api.get('/api/v1/gamification/achievements/user/demo_user');
            document.getElementById('gm-achievements').innerHTML = `<div class="grid-3">
                ${d.achievements.map(a => `<div class="card" style="text-align:center">
                    <div style="font-size:2rem">${a.icon ?? '🏅'}</div>
                    <div class="text-sm">${a.name}</div>
                    <div class="text-sm text-muted">${a.description}</div>
                    <span class="badge ${a.unlocked ? 'badge-green' : ''}">${a.unlocked ? 'Unlocked' : 'Locked'}</span>
                </div>`).join('')}
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadLeaderboard() {
        try {
            const d = await api.get('/api/v1/gamification/leaderboard/global?limit=10');
            document.getElementById('gm-leaderboard').innerHTML = `
                ${d.entries.map((e, i) => `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span class="mono text-sm">${i + 1}. ${e.username}</span>
                    <span class="badge badge-blue">${e.xp} XP</span>
                </div>`).join('')}`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadSkillTrees() {
        try {
            const d = await api.get('/api/v1/gamification/skill-trees');
            document.getElementById('gm-skills').innerHTML = d.trees.map(t =>
                `<div class="card">
                    <div class="flex-between"><h4>${t.name}</h4><span class="badge">${t.nodes.length} nodes</span></div>
                    <div class="text-sm text-muted">${t.description}</div>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadChallenges() {
        try {
            const d = await api.get('/api/v1/gamification/challenges?type=daily');
            document.getElementById('gm-challenges').innerHTML = d.challenges.map(c =>
                `<div class="card">
                    <div class="flex-between">
                        <span class="text-sm">${c.name}</span>
                        <span class="badge badge-blue">${c.xp_reward} XP</span>
                    </div>
                    <div class="text-sm text-muted">${c.description}</div>
                    <div style="background:var(--border);border-radius:4px;height:4px;margin-top:4px">
                        <div style="background:var(--primary);width:${Math.round((c.progress / c.target) * 100)}%;height:100%;border-radius:4px"></div>
                    </div>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async addXP() {
        const amount = parseInt(document.getElementById('gm-xp-amount').value, 10);
        const source = document.getElementById('gm-xp-source').value.trim() || 'manual';
        if (!amount || amount <= 0) { toast('Enter a positive XP amount', 'warn'); return; }
        try {
            await api.post('/api/v1/gamification/xp/add', { user_id: 'demo_user', amount, source });
            toast(`+${amount} XP added`, 'success');
            await this.loadProgress();
        } catch (e) { toast(e.message, 'error'); }
    }
};
