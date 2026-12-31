// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Account notification controls

window.notificationsPanel = {
    async activate() { await Promise.all([this.loadNotifications(), this.loadScoreRules()]); },
    deactivate() {},

    /** Use the current account. Only unread items offer a read action. */
    async loadNotifications() {
        try {
            const [{ notifications }, { unread }] = await Promise.all([
                api.get('/api/v1/notifications'),
                api.get('/api/v1/notifications/unread_count'),
            ]);
            document.getElementById('notif-unread').textContent = `${unread} unread`;
            const el = document.getElementById('notif-list');
            if (!notifications.length) { el.innerHTML = '<p class="text-muted">No notifications</p>'; return; }
            const accents = { urgent: 'red', high: 'red', medium: 'amber', normal: 'cyan' };
            el.replaceChildren(...notifications.map(n => {
                const status = n.read_at
                    ? panelNode('span', 'text-sm text-muted', 'Read')
                    : panelButton('btn btn-sm', () => this.markRead(n.notification_id), 'Mark read');
                const card = panelNode('div', 'card',
                    panelNode('div', 'flex-between', panelNode('span', 'badge', n.category), status),
                    panelNode('div', 'text-sm action-row', n.body),
                    panelNode('div', 'text-sm text-muted', new Date(n.created_at).toLocaleString()));
                const colour = accents[n.priority] || 'cyan';
                card.style.borderLeft = `3px solid var(--accent-${colour})`;
                return card;
            }));
        } catch (e) { toast(e.message, 'error'); }
    },

    async markRead(id) {
        try {
            await api.post(`/api/v1/notifications/${id}/read`, {});
            await this.loadNotifications();
        } catch (e) { toast(e.message, 'error'); }
    },

    async markAllRead() {
        try {
            await api.post('/api/v1/notifications/read_all', {});
            toast('All marked read', 'success');
            await this.loadNotifications();
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Only the matching single-channel alerts belong in this editor. */
    async loadScoreRules() {
        const el = document.getElementById('notif-scores');
        const view = panelNode('div', '', 'Loading alerts…');
        el.replaceChildren(view);
        try {
            const { rules } = await api.get('/api/v1/notifications/rules');
            const alerts = rules.filter(rule => rule.template_id === 'evs_milestone'
                && rule.channels.length === 1 && rule.channels[0] === 'in_app'
                && rule.conditions.length === 1 && rule.conditions[0].metric === 'score'
                && rule.conditions[0].operator === 'gte');
            view.replaceChildren(...alerts.map(rule => {
                const remove = panelButton('btn btn-sm btn-danger', () => this.removeRule(rule), 'Delete');
                remove.setAttribute('aria-label', `Delete alert ${rule.name}`);
                return panelNode('div', 'flex-between action-row',
                    panelNode('span', '', rule.name),
                    panelNode('span', 'mono text-sm', 'Score ≥ ' + rule.conditions[0].threshold),
                    remove);
            }));
            if (!alerts.length) view.textContent = 'No score alerts';
        } catch {
            view.textContent = 'Could not load score alerts.';
        }
    },

    /** The rule is account-scoped and never requests push or email delivery. */
    async createRule() {
        const name = document.getElementById('notif-rule-name');
        const minimum = document.getElementById('notif-threshold');
        if (!name.reportValidity() || !minimum.reportValidity()) return;
        try {
            await api.post('/api/v1/notifications/rules', {
                name: name.value.trim(),
                template_id: 'evs_milestone',
                channels: ['in_app'],
                conditions: [{ metric: 'score', operator: 'gte', threshold: minimum.valueAsNumber }],
            });
            toast('Alert saved', 'success');
            await this.loadScoreRules();
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Confirm the displayed rule before removing its exact ID. */
    async removeRule(rule) {
        if (!window.confirm(`Delete alert "${rule.name}"?`)) return;
        try {
            await api.del('/api/v1/notifications/rules/' + encodeURIComponent(rule.rule_id));
            await this.loadScoreRules();
        } catch (e) { toast(e.message, 'error'); }
    }
};
