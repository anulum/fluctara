// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Collaboration channels and messages

window.realtimePanel = {
    _channelId: null,

    async activate() { await this.loadChannels(); },
    deactivate() {},

    /** Read channel IDs from the authenticated membership list. */
    async loadChannels() {
        try {
            const { channels } = await api.get('/api/v1/collab/channels');
            const el = document.getElementById('rt-channels');
            el.replaceChildren(...channels.map(c => panelButton('card panel-choice',
                () => this.selectChannel(c.channel_id),
                panelNode('span', 'flex-between',
                    panelNode('span', 'choice-title', c.name),
                    panelNode('span', 'badge', c.channel_type)),
                panelNode('span', 'text-sm text-muted', `${c.members.length} members`))));
            if (!channels.length) el.append(panelNode('p', 'text-muted', 'No channels'));
        } catch (e) { toast(e.message, 'error'); }
    },

    async createChannel() {
        const name = document.getElementById('rt-channel-name').value.trim();
        if (!name) { toast('Channel name required', 'warn'); return; }
        try {
            await api.post('/api/v1/collab/channels', { name });
            toast('Channel created', 'success');
            await this.loadChannels();
        } catch (e) { toast(e.message, 'error'); }
    },

    /** An earlier response must never replace the newly selected conversation. */
    async selectChannel(id) {
        this._channelId = id;
        const el = document.getElementById('rt-messages');
        el.textContent = 'Loading messages…';
        try {
            const { messages } = await api.get(`/api/v1/collab/channels/${encodeURIComponent(id)}/messages`);
            if (id !== this._channelId) return;
            el.replaceChildren(...messages.reverse().map(m =>
                panelNode('div', 'action-row',
                    panelNode('div', 'flex-between',
                        panelNode('span', 'mono text-sm', m.sender_id),
                        panelNode('span', 'text-sm text-muted', new Date(m.created_at).toLocaleTimeString())),
                    panelNode('div', 'text-sm', m.content))
            ));
            if (!messages.length) el.append(panelNode('p', 'text-muted', 'No messages'));
            el.scrollTop = el.scrollHeight;
        } catch (e) {
            if (id !== this._channelId) return;
            el.textContent = 'Could not load messages.';
            toast(e.message, 'error');
        }
    },

    async sendMessage() {
        if (!this._channelId) { toast('Select a channel first', 'warn'); return; }
        const channel = this._channelId;
        const input = document.getElementById('rt-input');
        const content = input.value.trim();
        if (!content) { toast('Message required', 'warn'); return; }
        try {
            await api.post('/api/v1/collab/messages', { channel_id: channel, content });
            if (this._channelId !== channel) return;
            if (input.value.trim() === content) input.value = '';
            await this.selectChannel(channel);
        } catch (e) { toast(e.message, 'error'); }
    }
};
