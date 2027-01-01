// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Voice command suggestions and history

window.voicecmdPanel = {
    async activate() { await Promise.all([this.loadSuggestions(), this.loadCategories(), this.loadHistory()]); },
    deactivate() {},

    /** Selecting a suggestion fills the editor without submitting it. */
    async loadSuggestions() {
        try {
            const d = await api.get('/api/v1/voice/suggest');
            const el = document.getElementById('vc-suggestions');
            el.replaceChildren(...d.suggestions.map(s =>
                panelButton('badge', () => this.fillCommand(s.text), s.text)
            ));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadCategories() {
        try {
            const d = await api.get('/api/v1/voice/categories');
            const el = document.getElementById('vc-categories');
            el.classList.add('status-list');
            el.replaceChildren(...d.categories.map(c => panelBadge(c, 'blue')));
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadHistory() {
        try {
            const d = await api.get('/api/v1/voice/history');
            const el = document.getElementById('vc-history');
            replacePanelList(el, d.history.map(command =>
                panelNode('div', 'flex-between',
                    panelNode('span', 'mono text-sm', command.raw_text),
                    panelBadge(command.intent))), 'No command history');
        } catch (e) { toast(e.message, 'error'); }
    },

    fillCommand(text) { document.getElementById('vc-input').value = text; },

    async processCommand() {
        const text = document.getElementById('vc-input').value.trim();
        if (!text) { toast('Enter a command', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/voice/command', { text });
            document.getElementById('vc-response').replaceChildren(
                panelNode('div', 'card',
                    panelNode('div', 'flex-between', panelNode('h4', '', 'Response'),
                        panelNode('span', 'badge badge-green', d.intent)),
                    panelNode('p', 'text-sm', d.response),
                    panelNode('div', 'text-sm text-muted', `Confidence: ${(d.confidence * 100).toFixed(0)}%`))
            );
            await this.loadHistory();
        } catch (e) { toast(e.message, 'error'); }
    }
};
