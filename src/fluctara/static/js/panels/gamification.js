// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Achievements, leaderboard and challenges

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
            document.getElementById('gm-achievements').replaceChildren(...d.achievements.map(a =>
                panelNode('div', 'card',
                    panelNode('div', 'icon', a.icon ?? '🏅'),
                    panelNode('div', 'text-sm', a.name),
                    panelNode('div', 'text-sm text-muted', a.description),
                    a.earned ? panelBadge('Earned', 'green') : panelBadge('Locked'))));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadLeaderboard() {
        try {
            const d = await api.get('/api/v1/gamification/leaderboard/global?limit=10');
            const entries = d.leaderboard || [];
            replacePanelList(document.getElementById('gm-leaderboard'), entries.map(entry =>
                panelNode('div', 'flex-between list-entry',
                    panelNode('span', 'mono text-sm', entry.rank, '. ', entry.is_you ? 'You' : entry.display_name),
                    panelBadge(entry.xp + ' XP', 'blue'))), 'No one has joined the leaderboard yet');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadChallenges() {
        try {
            const d = await api.get('/api/v1/gamification/challenges/active');
            const challenges = d.challenges || [];
            replacePanelList(document.getElementById('gm-challenges'), challenges.map(c =>
                panelNode('div', 'card message-card',
                    panelNode('div', 'flex-between', panelNode('span', 'text-sm', c.name),
                        panelBadge(c.participant_count + ' joined', 'blue')),
                    panelNode('div', 'text-sm text-muted', c.description),
                    panelNode('div', 'text-sm separated', 'Goal: ', c.goal.target, ' ', c.goal.metric))),
                'No open challenges');
        } catch (e) { toast(e.message, 'error'); }
    }
};
