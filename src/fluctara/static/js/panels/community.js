// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Community sessions and challenges

window.communityPanel = {
    async activate() {
        await Promise.all([this.browseMarketplace(), this.loadActiveSessions(), this.loadChallenges()]);
    },
    deactivate() {},

    /** Show shared descriptions as text alongside their reported parameters. */
    async browseMarketplace() {
        try {
            const { protocols } = await api.post('/api/v1/community/marketplace/browse', { limit: 10 });
            const el = document.getElementById('cm-marketplace');
            el.replaceChildren(...protocols.map(p => {
                const details = [];
                if (p.parameters?.beat_hz != null) details.push(p.parameters.beat_hz + ' Hz');
                if (p.parameters?.duration_min != null) details.push(p.parameters.duration_min + ' min');
                details.push(p.rating_count ? '★ ' + p.rating : 'Unrated');
                return panelNode('div', 'card',
                    panelNode('div', 'flex-between',
                        panelNode('h4', '', p.name), panelNode('span', 'badge badge-blue', p.goal)),
                    panelNode('p', 'text-sm text-muted', p.description),
                    panelNode('div', 'mono text-sm', details.join(' · ')));
            }));
            if (!protocols.length) el.append(panelNode('p', 'text-muted', 'No protocols'));
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Offer entry only to waiting or scheduled sessions that have room. */
    async loadActiveSessions() {
        try {
            const [open, live] = await Promise.all([
                api.get('/api/v1/community/sessions/scheduled'),
                api.get('/api/v1/community/sessions/active'),
            ]);
            const el = document.getElementById('cm-sessions');
            const sessions = new Map([...open.sessions, ...live.sessions].map(s => [s.session_id, s]));
            el.replaceChildren(...Array.from(sessions.values(), s => {
                const count = panelNode('span', 'badge badge-green', s.participants.length + ' joined');
                const card = panelNode('div', 'card',
                    panelNode('div', 'flex-between', panelNode('h4', '', s.title), count),
                    panelNode('div', 'text-sm text-muted', s.mode + ' · Host: ' + s.host_name));
                if (s.status === 'active') {
                    card.append(panelNode('span', 'badge', 'In progress'));
                } else if (s.participants.length >= s.max_participants) {
                    card.append(panelNode('span', 'badge', 'Full'));
                } else {
                    card.append(this._joinButton('sessions', s.session_id, count, ' joined'));
                }
                return card;
            }));
            if (!sessions.size) el.append(panelNode('p', 'text-muted', 'No open or active sessions'));
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Preserve the challenge identifier even when displayed titles match. */
    async loadChallenges() {
        try {
            const { challenges } = await api.get('/api/v1/community/challenges/active');
            const el = document.getElementById('cm-challenges');
            el.replaceChildren(...challenges.map(c => {
                const count = panelNode('span', 'text-sm text-muted', c.participants.length + ' participants');
                return panelNode('div', 'card',
                    panelNode('div', 'flex-between',
                        panelNode('h4', '', c.title), panelNode('span', 'badge', c.challenge_type)),
                    panelNode('p', 'text-sm text-muted', c.description),
                    panelNode('div', 'flex-between action-row', count,
                        this._joinButton('challenges', c.challenge_id, count, ' participants')));
            }));
            if (!challenges.length) el.append(panelNode('p', 'text-muted', 'No challenges'));
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Commit membership feedback only after the server accepts this join. */
    _joinButton(group, id, count, suffix) {
        const button = panelButton('btn btn-sm btn-primary action-row', async () => {
            button.disabled = true;
            try {
                const item = await api.post(`/api/v1/community/${group}/${encodeURIComponent(id)}/join`);
                count.textContent = item.participants.length + suffix;
                button.textContent = 'Joined';
                toast(group === 'sessions' ? 'Joined session' : 'Joined challenge', 'success');
            } catch (e) {
                button.disabled = false;
                toast(e.message, 'error');
            }
        }, 'Join');
        return button;
    },

    async createProfile() {
        const display_name = document.getElementById('cm-display-name').value.trim();
        if (!display_name) { toast('Display name required', 'warn'); return; }
        try {
            await api.post('/api/v1/community/profiles', { display_name });
            toast('Profile created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
