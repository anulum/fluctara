// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Expanded protocol catalogue

window.expansionPanel = {
    _session: null,
    _busy: false,

    async activate() { await this.loadProtocols(); },
    deactivate() {},

    /** Keep catalogue identifiers and displayed references on the same choice. */
    async loadProtocols() {
        try {
            const d = await api.get('/api/v1/expansion/protocols');
            const el = document.getElementById('exp-protocols');
            el.replaceChildren(...d.protocols.map(p => {
                const button = panelButton('card protocol-card panel-choice', () => this.selectProtocol(p.id),
                    panelNode('span', 'choice-title', p.name),
                    panelNode('span', 'text-sm text-muted', p.description),
                    panelNode('span', 'text-sm', panelNode('span', 'mono',
                        `${p.frequency_range[0]}–${p.frequency_range[1]} Hz`), ` · ${p.duration_minutes} min`));
                for (const reference of p.references) {
                    button.append(panelNode('span', 'text-sm text-muted', reference));
                }
                button.value = p.id;
                return button;
            }));
            this._syncActions();
        } catch (e) { toast(e.message, 'error'); }
    },

    /** A score must belong to the visible session and its selected protocol. */
    _syncActions() {
        const root = document.getElementById('panel-expansion');
        const id = document.getElementById('exp-selected').value;
        for (const choice of root.querySelectorAll('#exp-protocols button')) {
            choice.setAttribute('aria-pressed', String(choice.value === id));
            choice.disabled = this._busy || !!this._session;
        }
        const start = root.querySelector('[data-action="startSession"]');
        start.disabled = !id || this._busy || !!this._session;
        for (const action of ['recordPain', 'recordAnxiety', 'stopSession']) {
            root.querySelector(`[data-action="${action}"]`).disabled = this._busy || !this._session;
        }
        document.getElementById('exp-session-id').textContent = this._session || '--';
    },

    async selectProtocol(id) {
        const selected = document.getElementById('exp-selected');
        selected.value = id;
        this._syncActions();
        const el = document.getElementById('exp-params');
        el.textContent = 'Loading parameters…';
        try {
            const d = await api.post(`/api/v1/expansion/protocols/${id}/params?intensity=0.5`);
            if (selected.value !== id) return;
            el.replaceChildren(panelNode('div', 'grid-2',
                panelNode('span', 'text-sm', `Target Hz: ${d.target_frequency_hz}`),
                panelNode('span', 'text-sm', `Carrier Hz: ${d.carrier_frequency_hz}`),
                panelNode('span', 'text-sm', `Duration: ${d.duration_minutes} min`),
                panelNode('span', 'text-sm', `Intensity: ${d.intensity}`)));
        } catch (e) {
            if (selected.value === id) el.textContent = 'Parameters unavailable.';
        }
    },

    /** Keep controls locked until the server accepts or refuses the requested change. */
    async _save(path, data, apply) {
        this._busy = true;
        this._syncActions();
        try {
            apply(await api.post('/api/v1/expansion/sessions/' + path, data));
        } catch (e) {
            toast(e.message, 'error');
        } finally {
            this._busy = false;
            this._syncActions();
        }
    },

    async startSession() {
        const protocol = document.getElementById('exp-selected').value;
        await this._save('start', { protocol }, record => {
            this._session = record.session_id;
            document.getElementById('exp-scores').replaceChildren();
            toast('Session started', 'success');
        });
    },

    recordPain() { return this._record('pain', 'Pain'); },
    recordAnxiety() { return this._record('anxiety', 'Anxiety'); },

    /** Show the saved history for each series without duplicating earlier entries. */
    async _record(kind, label) {
        const field = document.getElementById('exp-' + kind);
        if (!field.reportValidity()) return;
        await this._save(`${this._session}/${kind}`, { score: field.valueAsNumber }, record => {
            const list = document.getElementById('exp-scores');
            let row = list.querySelector(`[data-series="${kind}"]`);
            if (!row) {
                row = panelNode('div', 'text-sm');
                row.dataset.series = kind;
                list.append(row);
            }
            row.textContent = label + ': ' + record[kind + '_scores'].join(', ');
            field.value = '';
        });
    },

    async stopSession() {
        await this._save(this._session + '/stop?notes=completed', undefined, () => {
            this._session = null;
            toast('Session stopped', 'success');
        });
    }
};
