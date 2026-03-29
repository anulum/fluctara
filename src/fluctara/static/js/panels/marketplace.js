window.marketplacePanel = {
    async activate() {
        await Promise.all([this.loadFeatured(), this.loadTrending()]);
    },
    deactivate() {},

    _pluginCard(p) {
        const priceLabel = p.price ? `$${p.price.toFixed(2)}` : 'Free';
        const priceBadge = p.price ? 'badge-amber' : 'badge-green';
        return `<div class="card">
            <div class="flex-between"><h4>${p.name}</h4><span class="badge ${priceBadge}">${priceLabel}</span></div>
            <p class="text-sm text-muted">${p.description || ''}</p>
            <div class="flex-between" style="margin-top:4px">
                <span class="text-sm">${'\u2605'.repeat(Math.round(p.rating || 0))} <span class="text-muted">(${p.installs || 0})</span></span>
                <button class="btn btn-sm btn-primary" onclick="marketplacePanel.installPlugin('${p.id}')">Install</button>
            </div>
        </div>`;
    },

    async loadFeatured() {
        try {
            const d = await api.get('/api/v1/marketplace/featured');
            const el = document.getElementById('mp-featured');
            const plugins = d.plugins || [];
            el.innerHTML = plugins.length ? plugins.map(p => this._pluginCard(p)).join('') : '<p class="text-muted">No featured plugins</p>';
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTrending() {
        try {
            const d = await api.get('/api/v1/marketplace/trending');
            const el = document.getElementById('mp-trending');
            const plugins = d.plugins || [];
            el.innerHTML = plugins.length ? plugins.map(p => this._pluginCard(p)).join('') : '<p class="text-muted">No trending plugins</p>';
        } catch (e) { toast(e.message, 'error'); }
    },

    async searchPlugins() {
        const query = document.getElementById('mp-search').value.trim();
        if (!query) { toast('Enter search query', 'warn'); return; }
        try {
            const d = await api.get(`/api/v1/marketplace/plugins?query=${encodeURIComponent(query)}`);
            const el = document.getElementById('mp-results');
            const plugins = d.plugins || [];
            el.innerHTML = plugins.length ? plugins.map(p => this._pluginCard(p)).join('') : '<p class="text-muted">No results</p>';
        } catch (e) { toast(e.message, 'error'); }
    },

    async installPlugin(id) {
        const user_id = 'default';
        try {
            await api.post(`/api/v1/marketplace/plugins/${id}/install`, { user_id });
            toast('Plugin installed', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
