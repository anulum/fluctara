// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Goal selection and saved session blueprints

window.protocolgenPanel = {
    _selectedGoal: null,

    /** Show the account's saved blueprints and require a fresh choice on every visit. */
    async activate() {
        this._selectedGoal = null;
        document.querySelector('#panel-protocolgen [data-action="generateBlueprint"]').disabled = true;
        await Promise.all([this.loadGoals(), this.listBlueprints()]);
    },
    deactivate() {},

    /** Use one focusable button per goal. */
    async loadGoals() {
        try {
            const { goals } = await api.get('/api/v1/protocolgen/goals');
            const el = document.getElementById('pg-goals');
            replacePanelList(el, goals.map(({ goal }) => {
                const choice = panelButton('btn btn-sm', () => this.selectGoal(goal), goal.replaceAll('_', ' '));
                choice.value = goal;
                choice.setAttribute('aria-pressed', 'false');
                return choice;
            }), 'No goals available');
        } catch (e) { toast(e.message, 'error'); }
    },

    /** Select a goal without submitting a new blueprint. */
    selectGoal(goal) {
        this._selectedGoal = goal;
        for (const button of document.querySelectorAll('#pg-goals button')) {
            button.setAttribute('aria-pressed', String(button.value === goal));
        }
        document.querySelector('#panel-protocolgen [data-action="generateBlueprint"]').disabled = false;
    },

    /** Submit the chosen goal and a valid whole duration under the signed-in account. */
    async generateBlueprint() {
        const duration = document.getElementById('pg-duration');
        if (!duration.reportValidity()) return;
        const button = document.querySelector('#panel-protocolgen [data-action="generateBlueprint"]');
        button.disabled = true;
        try {
            const bp = await api.post('/api/v1/protocolgen/blueprints', {
                goal: this._selectedGoal, duration_seconds: duration.valueAsNumber,
            });
            this._renderBlueprint(bp);
            await this.listBlueprints();
            toast('Blueprint generated', 'success');
        } catch (e) { toast(e.message, 'error'); }
        finally { button.disabled = !this._selectedGoal; }
    },

    /** Render stage data as text. The returned object never enters an attribute. */
    _renderBlueprint(bp) {
        const card = panelNode('div', 'card', panelNode('h4', '', bp.goal),
            panelNode('div', 'text-sm text-muted', `${bp.total_duration_seconds}s · ${bp.stages.length} stages`));
        for (const stage of bp.stages) {
            card.append(panelNode('div', 'flex-between action-row',
                panelNode('span', 'badge', stage.stage),
                panelNode('span', 'text-sm text-muted', `${stage.duration_seconds}s`),
                panelNode('span', 'mono text-sm', `${stage.target_hz.toFixed(1)} Hz`)));
        }
        document.getElementById('pg-blueprint').replaceChildren(card);
    },

    /** Keep the original blueprint object with the button for that exact result. */
    async listBlueprints() {
        try {
            const { blueprints } = await api.get('/api/v1/protocolgen/blueprints');
            const el = document.getElementById('pg-list');
            replacePanelList(el, blueprints.map(bp =>
                panelButton('card panel-choice', () => this._renderBlueprint(bp),
                    panelNode('span', 'flex-between',
                        panelNode('span', 'choice-title', bp.goal),
                        panelNode('span', 'mono text-sm', `${bp.total_duration_seconds}s`)),
                    panelNode('span', 'text-sm text-muted', `${bp.stages.length} stages`))
            ), 'No blueprints');
        } catch (e) { toast(e.message, 'error'); }
    }
};
