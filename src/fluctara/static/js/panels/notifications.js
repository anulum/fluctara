window.notificationsPanel = {
    async activate() { await this.loadNotifications(); },
    deactivate() {},

    _userId() { return document.getElementById('notif-user').value.trim() || 'default'; },

    async loadNotifications() {
        const uid = this._userId();
        try {
            const d = await api.get(`/api/v1/notifications/${uid}`);
            const notifs = d.notifications || [];
            const unread = notifs.filter(n => !n.read_at).length;
            document.getElementById('notif-unread').textContent = unread;
            const el = document.getElementById('notif-list');
            if (!notifs.length) { el.innerHTML = '<p class="text-muted">No notifications</p>'; return; }
            el.innerHTML = notifs.map(n => `<div class="card" style="opacity:${n.read_at ? 0.6 : 1};border-left:3px solid ${n.priority === 'high' ? 'var(--danger)' : n.priority === 'medium' ? 'var(--warning)' : 'var(--accent-cyan)'}">
                <div class="flex-between">
                    <span class="badge">${n.category || 'info'}</span>
                    ${!n.read_at ? `<button class="btn btn-sm" onclick="notificationsPanel.markRead('${n.notification_id}')">Mark read</button>` : '<span class="text-sm text-muted">read</span>'}
                </div>
                <div class="text-sm" style="margin-top:4px">${n.body}</div>
                <div class="text-sm text-muted">${new Date(n.created_at).toLocaleString()}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async markRead(id) {
        try {
            await api.post(`/api/v1/notifications/${id}/read`, {});
            await this.loadNotifications();
        } catch (e) { toast(e.message, 'error'); }
    },

    async markAllRead() {
        const uid = this._userId();
        try {
            await api.post(`/api/v1/notifications/${uid}/read_all`, {});
            toast('All marked read', 'success');
            await this.loadNotifications();
        } catch (e) { toast(e.message, 'error'); }
    },

    async createRule() {
        const uid = this._userId();
        const el = document.getElementById('notif-rules');
        const condition = el.querySelector('[data-field="condition"]')?.value || 'threshold';
        const threshold = parseFloat(el.querySelector('[data-field="threshold"]')?.value) || 0.5;
        try {
            await api.post('/api/v1/notifications/rules', { user_id: uid, condition, threshold });
            toast('Rule created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
