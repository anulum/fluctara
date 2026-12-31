// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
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
        if (!items.length) { el.innerHTML = '<p class="text-muted">No items found</p>'; return; }
        el.innerHTML = items.map(i => `<div class="card protocol-card">
            <div class="flex-between">
                <h3>${i.title}</h3>
                <div class="flex-row">
                    <span class="badge badge-blue">${i.category}</span>
                    ${i.featured ? '<span class="badge badge-green">Featured</span>' : ''}
                    ${i.premium ? '<span class="badge badge-red">Premium</span>' : ''}
                </div>
            </div>
            <p class="text-sm text-muted" style="margin:4px 0">${i.description}</p>
            <div class="flex-row text-sm" style="gap:var(--space-md)">
                <span>${i.duration_minutes}min</span>
                <span>${i.beat_frequency}Hz</span>
                <span>&#9733; ${i.rating.toFixed(1)} (${i.rating_count})</span>
                <span>&#9654; ${i.play_count.toLocaleString()}</span>
            </div>
            <div style="margin-top:var(--space-sm)">
                ${i.tags.map(t => `<span class="badge" style="font-size:0.65rem">${t}</span>`).join(' ')}
            </div>
        </div>`).join('');
    },

    async loadPlaylists() {
        try {
            const d = await api.get('/api/v1/content/playlists');
            const el = document.getElementById('content-playlists');
            if (!d.playlists.length) { el.innerHTML = '<p class="text-muted">No playlists</p>'; return; }
            el.replaceChildren(...d.playlists.map(p =>
                panelNode('div', 'card', panelNode('h4', '', p.title),
                    panelNode('p', 'text-sm text-muted',
                        `${p.description || 'No description'} · ${p.content_ids.length} items`))
            ));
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
