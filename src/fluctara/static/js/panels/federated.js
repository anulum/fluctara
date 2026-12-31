// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Federated experiment controls

window.federatedPanel = {
    _visit: null,

    /** Restrict round controls to the operator records returned for this visit. */
    async activate() {
        const visit = {};
        this._visit = visit;
        const create = document.getElementById('fl-create');
        create.classList.add('hidden');
        const experiments = document.getElementById('fl-experiments');
        const members = document.getElementById('fl-participants');
        const privacy = document.getElementById('fl-privacy');
        experiments.textContent = 'Loading experiments…';
        members.replaceChildren();
        privacy.replaceChildren(panelNode('h4', '', 'Round privacy'));
        try {
            const [{ experiments: rows }, { participants }] = await Promise.all([
                api.get('/api/v1/federated/experiments'),
                api.get('/api/v1/federated/participants'),
            ]);
            if (this._visit !== visit) return;
            const active = new Set();
            create.classList.remove('hidden');
            for (const person of participants) {
                if (!person.revoked) active.add(person.participant_id);
                members.append(panelNode('div', 'flex-between',
                    panelNode('span', 'text-sm', person.display_name),
                    panelNode('span', 'mono text-sm', person.participant_id),
                    panelNode('span', 'badge', person.revoked ? 'Revoked' : 'Registered')));
            }
            if (!participants.length) members.textContent = 'No participants';
            experiments.replaceChildren(...rows.map(row => this._experimentCard(row, active)));
            if (!rows.length) experiments.textContent = 'No experiments';
            privacy.append(panelNode('p', 'text-muted', 'Select an experiment to view its privacy report.'));
        } catch (e) {
            if (this._visit !== visit) return;
            experiments.textContent = e.status === 403 ? 'Operator access required.' : 'Could not load experiments.';
        }
    },

    /** Discard pending results if the operator leaves this panel. */
    deactivate() {
        this._visit = null;
        document.getElementById('fl-create').classList.add('hidden');
    },

    /** Count only registrations still eligible for an experiment. */
    _experimentCard(row, active) {
        const count = row.participants.filter(id => active.has(id)).length;
        const start = panelButton('btn btn-sm', () => this.startRound(row.experiment_id, start), 'Start Round');
        start.disabled = count < row.min_participants;
        const privacy = panelButton('btn btn-sm', () => this._showPrivacy(row), 'View privacy');
        return panelNode('div', 'card',
            panelNode('div', 'flex-between',
                panelNode('h4', '', row.name), panelNode('span', 'badge badge-blue', row.status)),
            panelNode('div', 'text-sm text-muted',
                `${row.rounds.length} ${row.rounds.length === 1 ? 'round' : 'rounds'} · `,
                `Active participants ${count} · Minimum ${row.min_participants}`),
            panelNode('div', 'flex-between action-row', privacy, start));
    },

    /** Describe only the privacy mechanism reported by this experiment. */
    async _showPrivacy(row) {
        const el = document.getElementById('fl-privacy');
        const view = panelNode('div', '', panelNode('h4', '', 'Round privacy · ', row.name));
        el.replaceChildren(view);
        try {
            const report = await api.get(`/api/v1/federated/experiments/${row.experiment_id}/privacy`);
            const warning = panelNode('p', 'text-sm', 'These rounds do not apply differential privacy.');
            warning.hidden = report.rounds_apply_dp;
            view.append(warning,
                panelNode('p', 'text-sm', 'Privacy mechanism · ', report.mechanism),
                panelNode('p', 'text-sm', 'Reported ε spent · ' + report.epsilon_spent),
                panelNode('p', 'text-sm text-muted', 'Separate differential privacy endpoints'),
                panelNode('ul', 'mono text-sm', ...report.dp_endpoints.map(path => panelNode('li', '', path))));
        } catch (e) {
            view.append(panelNode('p', 'text-muted', 'Privacy report unavailable.'));
        }
    },

    /** Create a named experiment only from the operator view. */
    async createExperiment() {
        const name = document.getElementById('fl-name');
        const minimum = document.getElementById('fl-minimum');
        if (!name.reportValidity() || !minimum.reportValidity()) return;
        const visit = this._visit;
        try {
            await api.post('/api/v1/federated/experiments', {
                name: name.value.trim(), min_participants: minimum.valueAsNumber,
            });
            if (this._visit !== visit) return;
            toast('Experiment created', 'success');
            await this.activate();
        } catch (e) { toast(e.message, 'error'); }
    },

    /** A second click must never open a duplicate round. */
    async startRound(id, button) {
        const visit = this._visit;
        button.disabled = true;
        try {
            const d = await api.post(`/api/v1/federated/experiments/${id}/rounds/start`);
            if (this._visit !== visit) return;
            toast(`Round ${d.round_id} started`, 'success');
            await this.activate();
        } catch (e) {
            button.disabled = false;
            toast(e.message, 'error');
        }
    }
};
