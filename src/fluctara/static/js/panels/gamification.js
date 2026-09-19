// Display names are chosen by accounts; every server string is escaped before it
// reaches innerHTML.
function gamificationEscape(value) {
    return String(value).replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch]);
}

window.gamificationPanel = {
    async activate() {
        await Promise.all([this.loadProgress(), this.loadAchievements(), this.loadLeaderboard(), this.loadChallenges()]);
    },
    deactivate() {},

    async loadProgress() {
        try {
            const [d, curve] = await Promise.all([
                api.get('/api/v1/gamification/progress'),
                api.get('/api/v1/gamification/levels'),
            ]);
            document.getElementById('gm-level').textContent = d.level ?? '--';
            document.getElementById('gm-streak').textContent = d.streak_days ?? 0;
            document.getElementById('gm-coins').textContent = d.coins ?? 0;
            const level = (curve.levels || []).find(l => l.level === d.level);
            const into = level ? d.xp - level.xp_required : 0;
            const span = level ? level.xp_to_next : 0;
            const pct = span > 0 ? Math.min(100, (into / span) * 100) : 100;
            document.getElementById('gm-xp-fill').style.width = `${pct}%`;
            document.getElementById('gm-xp-label').textContent = span > 0
                ? `${into} / ${span} XP to level ${d.level + 1} (${d.xp} XP total)`
                : `${d.xp} XP (top level)`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadAchievements() {
        try {
            const d = await api.get('/api/v1/gamification/achievements/user');
            document.getElementById('gm-achievements').innerHTML =
                d.achievements.map(a => `<div class="card" style="text-align:center">
                    <div style="font-size:2rem">${gamificationEscape(a.icon ?? '🏅')}</div>
                    <div class="text-sm">${gamificationEscape(a.name)}</div>
                    <div class="text-sm text-muted">${gamificationEscape(a.description)}</div>
                    <span class="badge ${a.earned ? 'badge-green' : ''}">${a.earned ? 'Earned' : 'Locked'}</span>
                </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadLeaderboard() {
        try {
            const d = await api.get('/api/v1/gamification/leaderboard/global?limit=10');
            const entries = d.leaderboard || [];
            document.getElementById('gm-leaderboard').innerHTML = entries.length
                ? entries.map(e => `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                    <span class="mono text-sm">${e.rank}. ${e.is_you ? 'You' : gamificationEscape(e.display_name)}</span>
                    <span class="badge badge-blue">${e.xp} XP</span>
                </div>`).join('')
                : '<p class="text-muted">No one has joined the leaderboard yet</p>';
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadChallenges() {
        try {
            const d = await api.get('/api/v1/gamification/challenges/active');
            const challenges = d.challenges || [];
            document.getElementById('gm-challenges').innerHTML = challenges.length
                ? challenges.map(c => `<div class="card" style="margin-bottom:var(--space-sm)">
                        <div class="flex-between">
                            <span class="text-sm">${gamificationEscape(c.name)}</span>
                            <span class="badge badge-blue">${c.participant_count} joined</span>
                        </div>
                        <div class="text-sm text-muted">${gamificationEscape(c.description)}</div>
                        <div class="text-sm" style="margin-top:4px">Goal: ${c.goal.target} ${gamificationEscape(c.goal.metric)}</div>
                    </div>`).join('')
                : '<p class="text-muted">No open challenges</p>';
        } catch (e) { toast(e.message, 'error'); }
    }
};
