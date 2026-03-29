window.contentPanel = {
    async activate() { await this.loadFeatured(); await this.loadCategories(); },
    deactivate() {},

    async loadFeatured() {
        try {
            const d = await api.get('/api/v1/content/featured');
            this._renderItems(d.items, 'content-featured');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadCategories() {
        try {
            const d = await api.get('/api/v1/content/categories');
            const el = document.getElementById('content-cats');
            el.innerHTML = d.categories.map(c =>
                `<button class="btn btn-sm btn-secondary" onclick="contentPanel.browse('${c.category}')">${c.category} (${c.count})</button>`
            ).join(' ');
        } catch (e) { toast(e.message, 'error'); }
    },

    async browse(category) {
        try {
            const d = await api.get(`/api/v1/content/items?category=${category}`);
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
            el.innerHTML = d.playlists.map(p => `<div class="card">
                <h4>${p.title}</h4>
                <p class="text-sm text-muted">${p.description || 'No description'} &middot; ${p.content_ids.length} items</p>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createPlaylist() {
        const title = document.getElementById('content-pl-title').value.trim();
        if (!title) { toast('Title required', 'warn'); return; }
        try {
            await api.post('/api/v1/content/playlists', { title, user_id: 'default' });
            toast('Playlist created', 'success');
            await this.loadPlaylists();
        } catch (e) { toast(e.message, 'error'); }
    }
};
