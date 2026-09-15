/**
 * Wearables v2 panel: lists the hardware v2 providers with the integration status and
 * requirement the server reports, and lets the signed-in account mark a connection stored
 * by an earlier version as disconnected. No provider integration exists, so the panel
 * offers no token entry and no provider readings.
 */
window.hardwarev2Panel = {
    /** Load the provider list when the panel opens. */
    async activate() { await this.loadProviders(); },

    /** Nothing to release when the panel closes. */
    deactivate() {},

    /** Escape a value for interpolation into HTML. */
    _escape(value) {
        const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
        return String(value ?? '').replace(/[&<>"']/g, ch => entities[ch]);
    },

    /** Render one provider card with its integration and any stored connection. */
    _providerCard(provider, status) {
        const esc = value => this._escape(value);
        const stored = status && status.status !== 'not_connected' ? status.status : null;
        const storedLine = stored
            ? `<div class="text-sm" style="margin-top:2px">Stored connection: <span class="mono">${esc(stored)}</span></div>`
            : '';
        const disconnect = stored && stored !== 'disconnected'
            ? `<div style="margin-top:8px"><button class="btn btn-sm btn-danger" onclick="hardwarev2Panel.disconnectDevice('${esc(provider.provider_id)}')">Disconnect</button></div>`
            : '';
        return `<div class="card">
                <div class="flex-between">
                    <h4>${esc(provider.name || provider.provider_id)}</h4>
                    <span class="badge">${esc(provider.integration)}</span>
                </div>
                <div class="text-sm" style="margin-top:4px">${(provider.features || []).map(esc).join(' &middot; ')}</div>
                <div class="text-sm text-muted" style="margin-top:2px">${esc(provider.requirement)}</div>
                ${storedLine}
                ${disconnect}
            </div>`;
    },

    /** Load providers and the caller's stored connection for each. */
    async loadProviders() {
        try {
            const d = await api.get('/api/v1/hardwarev2/providers');
            const providers = d.providers || [];
            const statuses = await Promise.all(providers.map(p =>
                api.get(`/api/v1/hardwarev2/status/${encodeURIComponent(p.provider_id)}`).catch(() => null)
            ));
            document.getElementById('hw-providers').innerHTML =
                providers.map((p, i) => this._providerCard(p, statuses[i])).join('')
                || '<p class="text-muted">No providers listed</p>';
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Mark the caller's stored connection for a provider as disconnected. */
    async disconnectDevice(provider) {
        try {
            await api.post(`/api/v1/hardwarev2/providers/${encodeURIComponent(provider)}/disconnect`);
            toast(`${provider} marked disconnected`, 'info');
            await this.loadProviders();
        } catch (e) { toast(e.message, 'error'); }
    },
};
