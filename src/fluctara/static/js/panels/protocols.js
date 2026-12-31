// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Protocol selection and generation

window.protocolsPanel = {
    _audioUrl: null,
    _selection: null,
    _session: null,

    /** Refresh the catalogue without reusing listeners from the previous visit. */
    async activate() {
        const type = document.getElementById('proto-selected').value;
        await Promise.all([this.loadTypes(), this.selectProtocol(type)]);
    },

    /** Release a downloaded WAV and invalidate outstanding selections. */
    deactivate() {
        this._selection = null;
        this._clearAudio();
    },

    /** Keep a generated file available only for the current selection. */
    _clearAudio() {
        if (this._audioUrl) URL.revokeObjectURL(this._audioUrl);
        this._audioUrl = null;
        document.getElementById('proto-result').replaceChildren();
    },

    /** Build keyboard-operable cards from the server's protocol catalogue. */
    async loadTypes() {
        try {
            const { types } = await api.get('/api/v1/protocols/types');
            const el = document.getElementById('proto-types');
            el.replaceChildren(...types.map(type =>
                panelButton('card protocol-card panel-choice', () => this.selectProtocol(type),
                    panelNode('span', 'choice-title', type.charAt(0).toUpperCase() + type.slice(1)),
                    panelNode('span', 'text-sm text-muted', 'Show details'))
            ));
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Keep the detail view, its generation action and session choice in sync. */
    async selectProtocol(type) {
        const selection = { type };
        this._selection = selection;
        this._clearAudio();
        const el = document.getElementById('proto-info');
        el.textContent = 'Loading details…';
        document.getElementById('proto-selected').value = type;
        try {
            const info = await api.get(`/api/v1/protocols/info/${encodeURIComponent(type)}`);
            if (selection !== this._selection) return;
            const card = panelNode('div', 'card',
                panelNode('h3', '', info.name),
                panelNode('div', 'grid-2 action-row',
                    panelNode('div', 'text-sm', `Duration: ${info.duration_minutes} min`),
                    panelNode('div', 'text-sm', `Frequency: ${info.frequency || '--'}`)));
            for (const [label, entries] of [['References', info.references], ['Contraindications', info.contraindications]]) {
                if (entries?.length) {
                    card.append(panelNode('h4', 'action-row', label),
                        panelNode('ul', 'text-sm', ...entries.map(text => panelNode('li', '', text))));
                }
            }
            if (['gamma', 'vagus', 'hrv', 'tinnitus'].includes(type)) {
                const render = panelButton('btn btn-primary action-row',
                    () => this.generate(selection, render), 'Generate Audio');
                card.append(render);
            } else {
                card.append(panelNode('p', 'text-sm text-muted action-row', 'No audio generator for this type.'));
            }
            el.replaceChildren(card);
        } catch (e) {
            if (selection !== this._selection) return;
            el.textContent = 'Could not load protocol details.';
            toast(e.message, 'error');
        }
    },

    /** Offer the WAV response for download. Generation alone never starts playback. */
    async generate(selection, button) {
        const { type } = selection;
        const duration = document.getElementById('proto-duration');
        if (!duration.reportValidity()) return;
        button.disabled = true;
        try {
            const file = await api.binary(`/api/v1/protocols/${type}/generate`,
                { duration_s: duration.valueAsNumber });
            if (selection !== this._selection) return;
            this._clearAudio();
            this._audioUrl = URL.createObjectURL(file);
            const link = panelNode('a', 'btn btn-primary', `Download ${type} audio (WAV)`);
            link.href = this._audioUrl;
            link.download = `fluctara-${type}.wav`;
            document.getElementById('proto-result').append(link);
            toast(`${type} audio generated`, 'success');
        } catch (e) {
            if (selection === this._selection) toast(e.message, 'error');
        } finally {
            button.disabled = false;
        }
    },

    /** Permit only one state transition at a time, including after a rejected request. */
    _sessionButtons(busy) {
        const panel = document.getElementById('panel-protocols');
        panel.querySelector('[data-action="startSession"]').disabled = busy || !!this._session;
        panel.querySelector('[data-action="stopSession"]').disabled = busy || !this._session;
        document.getElementById('proto-session-id').textContent = this._session || '--';
    },

    async startSession() {
        const type = document.getElementById('proto-selected').value;
        this._sessionButtons(true);
        try {
            const d = await api.post('/api/v1/protocols/sessions/start', { protocol_type: type });
            this._session = d.session_id;
            toast('Protocol session started', 'success');
        } catch (e) { toast(e.message, 'error'); }
        finally { this._sessionButtons(false); }
    },

    async stopSession() {
        this._sessionButtons(true);
        try {
            await api.post(`/api/v1/protocols/sessions/${encodeURIComponent(this._session)}/stop`);
            this._session = null;
            toast('Session stopped', 'success');
        } catch (e) { toast(e.message, 'error'); }
        finally { this._sessionButtons(false); }
    }
};
