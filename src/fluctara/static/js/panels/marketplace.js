// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Plugin catalogue and installation

window.marketplacePanel = {
    _installed: new Set(),
    _pending: new Set(),
    _installStatus: 'Checking…',

    /** Never carry an earlier account's installs into a new view. */
    async activate() {
        this._installed = new Set();
        this._installStatus = 'Checking…';
        document.getElementById('mp-featured').replaceChildren();
        document.getElementById('mp-trending').replaceChildren();
        document.getElementById('mp-results').replaceChildren();
        await Promise.all([this.loadFeatured(), this.loadTrending(), this.loadInstalls()]);
    },
    /** Forget account records when leaving. An outstanding POST can still complete. */
    deactivate() {
        this._installed = null;
        this._installStatus = 'Checking…';
    },

    /** Render server prices in cents and install the exact displayed plugin. */
    _pluginCard(p) {
        const price = p.price_cents ? `$${(p.price_cents / 100).toFixed(2)}` : 'Free';
        const badge = p.price_cents ? 'badge-amber' : 'badge-green';
        const install = panelButton('btn btn-sm btn-primary', () => this.installPlugin(p.plugin_id), 'Install');
        install.dataset.plugin = p.plugin_id;
        this._syncButton(install);
        return panelNode('div', 'card',
            panelNode('div', 'flex-between',
                panelNode('h4', '', p.name), panelNode('span', `badge ${badge}`, price)),
            panelNode('p', 'text-sm text-muted', p.description),
            panelNode('div', 'flex-between action-row',
                panelNode('span', 'text-sm', '★'.repeat(Math.round(p.rating)),
                    panelNode('span', 'text-muted', ` (${p.installs})`)),
                install));
    },

    /** Replace cards and their listeners as one list. */
    _showPlugins(id, plugins, empty) {
        const list = document.getElementById(id);
        replacePanelList(list, plugins.map(p => this._pluginCard(p)), empty);
    },

    async loadFeatured() {
        try {
            const d = await api.get('/api/v1/marketplace/featured');
            this._showPlugins('mp-featured', d.plugins, 'No featured plugins');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadTrending() {
        try {
            const d = await api.get('/api/v1/marketplace/trending');
            this._showPlugins('mp-trending', d.plugins, 'No trending plugins');
        } catch (e) { toast(e.message, 'error'); }
    },

    async searchPlugins() {
        const query = document.getElementById('mp-search').value.trim();
        if (!query) { toast('Enter search query', 'warn'); return; }
        try {
            const d = await api.get(`/api/v1/marketplace/search?query=${encodeURIComponent(query)}`);
            this._showPlugins('mp-results', d.plugins, 'No results');
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Each card reflects a single pending operation or a confirmed installation. */
    _syncButton(button) {
        const id = button.dataset.plugin;
        const installed = this._installed?.has(id);
        const status = this._installStatus ||
            (installed ? 'Installed' : this._pending.has(id) ? 'Installing…' : '');
        button.disabled = !!status;
        button.textContent = status || 'Install';
    },

    /** Synchronise duplicates across featured, trending and search in one pass. */
    _syncButtons() {
        document.querySelectorAll('#panel-marketplace [data-plugin]').forEach(button => this._syncButton(button));
    },

    /** Keep responses tied to the account view that requested them. */
    async loadInstalls() {
        const records = this._installed;
        const result = await api.get('/api/v1/marketplace/installs').catch(() => null);
        if (records !== this._installed) return;
        if (result) {
            for (const entry of result.installs) records.add(entry.plugin_id);
            this._installStatus = '';
        } else {
            this._installStatus = 'Status unavailable';
            toast('Could not check installations. Reopen Marketplace to retry.', 'warn');
        }
        this._syncButtons();
    },

    /** Disable every copy before sending. On a revisit, read back the signed-in account. */
    async installPlugin(id) {
        const records = this._installed;
        this._pending.add(id);
        this._syncButtons();
        try {
            await api.post(`/api/v1/marketplace/plugins/${encodeURIComponent(id)}/install`);
            if (records === this._installed) {
                records.add(id);
                toast('Plugin installed', 'success');
            } else if (this._installed) {
                await this.loadInstalls();
            }
        } catch (e) {
            toast(e.message, 'error');
        } finally {
            this._pending.delete(id);
            this._syncButtons();
        }
    }
};
