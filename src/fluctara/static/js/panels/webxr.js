// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Spatial environments and session details

window.webxrPanel = {
    async activate() { await this.loadEnvironments(); },
    deactivate() {},

    async loadEnvironments() {
        try {
            const d = await api.get('/api/v1/webxr/environments');
            const el = document.getElementById('xr-environments');
            replacePanelList(el, d.environments.map(environment => {
                const card = panelNode('div', 'card',
                    panelHeading(environment.name || environment.environment, panelBadge(environment.id, 'blue')));
                const properties = [
                    ['Type', environment.type], ['Spatial audio', environment.spatial_audio],
                    ['Reverb', environment.audio_reverb], ['Particles', environment.particle_count],
                    ['Ambient', environment.ambient_intensity], ['Fog', environment.fog_density],
                ];
                for (const [label, value] of properties) {
                    if (value == null) continue;
                    const text = typeof value === 'boolean' ? (value ? 'Yes' : 'No') : value;
                    card.append(panelNode('div', 'text-sm text-muted', label, ': ', text));
                }
                return card;
            }), 'No environments available');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createSession() {
        const session_type = document.getElementById('xr-type').value;
        const visual = document.getElementById('xr-viz').selectedOptions[0].textContent;
        if (!session_type) { toast('Session type required', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/webxr/sessions', { session_type });
            const el = document.getElementById('xr-session');
            const card = panelNode('div', 'card',
                panelHeading('Session ' + d.session_id, panelBadge(d.status || d.state, 'green')),
                panelNode('div', 'grid-2 spaced',
                    panelNode('div', '', panelNode('span', 'text-sm text-muted', 'Type: '),
                        panelNode('span', 'mono', d.session_type)),
                    panelNode('div', '', panelNode('span', 'text-sm text-muted', 'Local selection: '),
                        panelNode('span', 'mono', visual))));
            if (d.audio_sources?.length) {
                const names = d.audio_sources.map(source => source.name);
                card.append(panelNode('div', 'text-sm separated', 'Audio: ', names.join(', ')));
            }
            el.replaceChildren(card);
            toast('XR session created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
