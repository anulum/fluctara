window.realtimePanel = {
    _channelId: null,

    async activate() { await this.loadChannels(); },
    deactivate() {},

    async loadChannels() {
        try {
            const d = await api.get('/api/v1/collab/channels');
            const el = document.getElementById('rt-channels');
            const channels = d.channels || [];
            if (!channels.length) { el.innerHTML = '<p class="text-muted">No channels</p>'; return; }
            el.innerHTML = channels.map(c => `<div class="card" onclick="realtimePanel.selectChannel('${c.id}')" style="cursor:pointer">
                <div class="flex-between"><h4>${c.name}</h4><span class="badge">${c.channel_type}</span></div>
                <div class="text-sm text-muted">${c.member_count || 0} members</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createChannel() {
        const name = document.getElementById('rt-channel-name').value.trim();
        const created_by = document.getElementById('rt-sender').value.trim();
        if (!name || !created_by) { toast('Name and sender required', 'warn'); return; }
        try {
            await api.post('/api/v1/collab/channels', { name, channel_type: 'general', created_by });
            toast('Channel created', 'success');
            await this.loadChannels();
        } catch (e) { toast(e.message, 'error'); }
    },

    async selectChannel(id) {
        this._channelId = id;
        try {
            const d = await api.get(`/api/v1/collab/channels/${id}/messages`);
            const el = document.getElementById('rt-messages');
            const msgs = d.messages || [];
            if (!msgs.length) { el.innerHTML = '<p class="text-muted">No messages</p>'; return; }
            el.innerHTML = msgs.map(m => `<div style="padding:4px 0;border-bottom:1px solid var(--border)">
                <span class="mono text-sm" style="color:var(--accent-cyan)">${m.sender_id}</span>
                <span class="text-sm text-muted" style="float:right">${new Date(m.created_at).toLocaleTimeString()}</span>
                <div class="text-sm">${m.content}</div>
            </div>`).join('');
            el.scrollTop = el.scrollHeight;
        } catch (e) { toast(e.message, 'error'); }
    },

    async sendMessage() {
        if (!this._channelId) { toast('Select a channel first', 'warn'); return; }
        const sender_id = document.getElementById('rt-sender').value.trim();
        const content = document.getElementById('rt-input').value.trim();
        if (!sender_id || !content) { toast('Sender and message required', 'warn'); return; }
        try {
            await api.post('/api/v1/collab/messages', { channel_id: this._channelId, sender_id, content });
            document.getElementById('rt-input').value = '';
            await this.selectChannel(this._channelId);
        } catch (e) { toast(e.message, 'error'); }
    }
};
