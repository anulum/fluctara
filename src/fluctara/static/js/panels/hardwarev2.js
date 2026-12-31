// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Wearable provider record management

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

    /** Return a card that only offers disconnection for a stored, active record. */
    _providerCard(provider, status) {
        const card = panelNode('div', 'card',
            panelNode('div', 'flex-between',
                panelNode('h4', '', provider.name),
                panelNode('span', 'badge', provider.integration)),
            panelNode('div', 'mono text-sm', provider.provider_id),
            panelNode('div', 'text-sm', provider.features.join(' · ')),
            panelNode('div', 'text-sm text-muted', provider.requirement));
        if (status && status.status !== 'not_connected') {
            card.append(panelNode('div', 'text-sm', 'Stored connection: ', panelNode('span', 'mono', status.status)));
            if (status.status !== 'disconnected') {
                card.append(panelButton('btn btn-sm btn-danger action-row',
                    () => this.disconnectDevice(provider.provider_id), 'Disconnect'));
            }
        }
        return card;
    },

    /** Load providers and the caller's stored connection for each. */
    async loadProviders() {
        try {
            const d = await api.get('/api/v1/hardwarev2/providers');
            const providers = d.providers || [];
            const statuses = await Promise.all(providers.map(p =>
                api.get(`/api/v1/hardwarev2/status/${encodeURIComponent(p.provider_id)}`).catch(() => null)
            ));
            const list = document.getElementById('hw-providers');
            const cards = providers.map((p, i) => this._providerCard(p, statuses[i]));
            replacePanelList(list, cards, 'No providers listed');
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
