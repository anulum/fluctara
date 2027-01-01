// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Content catalogue and playlists

window.contentPanel = {
    async activate() { await this.loadFeatured(); await this.loadCategories(); },
    deactivate() {},

    async loadFeatured() {
        try {
            const d = await api.get('/api/v1/content/featured');
            this._renderItems(d.items, 'content-featured');
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Browse the exact category shown beside each count. */
    async loadCategories() {
        try {
            const d = await api.get('/api/v1/content/categories');
            const el = document.getElementById('content-cats');
            el.replaceChildren(...d.categories.map(c =>
                panelButton('btn btn-sm btn-secondary', () => this.browse(c.category),
                    `${c.category} (${c.count})`)
            ));
        } catch (e) { toast(e.message, 'error'); }
    },

    async browse(category) {
        try {
            const d = await api.get(`/api/v1/content/items?category=${encodeURIComponent(category)}`);
            this._renderItems(d.items, 'content-browse');
        } catch (e) { toast(e.message, 'error'); }
    },

    async search() {
        const q = document.getElementById('content-search').value.trim();
        if (!q) return;
        try {
            const d = await api.get(`/api/v1/content/items?search=${encodeURIComponent(q)}`);
            this._renderItems(d.items, 'content-browse');
        } catch (e) { toast(e.message, 'error'); }
    },

    _renderItems(items, targetId) {
        const el = document.getElementById(targetId);
        replacePanelList(el, items.map(item => {
            const badges = panelNode('div', 'flex-row', panelBadge(item.category, 'blue'));
            if (item.featured) badges.append(panelBadge('Featured', 'green'));
            if (item.premium) badges.append(panelBadge('Premium', 'red'));
            return panelNode('div', 'card protocol-card',
                panelNode('div', 'flex-between', panelNode('h3', '', item.title), badges),
                panelNode('p', 'text-sm text-muted separated compact', item.description),
                panelNode('div', 'flex-row text-sm',
                    panelNode('span', '', item.duration_minutes, 'min'),
                    panelNode('span', '', item.beat_frequency, 'Hz'),
                    panelNode('span', '', `★ ${item.rating.toFixed(1)} (${item.rating_count})`),
                    panelNode('span', '', '▶ ', item.play_count.toLocaleString())),
                panelNode('div', 'status-list spaced', ...item.tags.map(tag => panelBadge(tag))));
        }), 'No items found');
    },

    async loadPlaylists() {
        try {
            const d = await api.get('/api/v1/content/playlists');
            const el = document.getElementById('content-playlists');
            replacePanelList(el, d.playlists.map(p =>
                panelNode('div', 'card', panelNode('h4', '', p.title),
                    panelNode('p', 'text-sm text-muted',
                        `${p.description || 'No description'} · ${p.content_ids.length} items`))),
                'No playlists');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createPlaylist() {
        const title = document.getElementById('content-pl-title').value.trim();
        if (!title) { toast('Title required', 'warn'); return; }
        try {
            await api.post('/api/v1/content/playlists', { title });
            toast('Playlist created', 'success');
            await this.loadPlaylists();
        } catch (e) { toast(e.message, 'error'); }
    }
};
