// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Language coverage and accessibility results

window.i18nuiPanel = {
    async activate() { await Promise.all([this.loadLanguages(), this.loadColorBlindModes()]); },
    deactivate() {},

    async loadLanguages() {
        try {
            const d = await api.get('/api/v1/i18n/languages');
            const el = document.getElementById('i18n-languages');
            replacePanelList(el, d.languages.map(language => panelNode('div', 'card',
                panelNode('div', 'flex-between',
                    panelNode('h4', '', language.name, ' ', panelNode('span', 'mono text-sm text-muted', language.code)),
                    panelBadge(language.dir.toUpperCase(), language.dir === 'rtl' ? 'red' : 'blue')),
                panelNode('div', 'text-sm text-muted', language.native || language.name,
                    language.coverage == null ? '' : ' · Coverage: ' + language.coverage + '%'))),
                'No languages configured');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadColorBlindModes() {
        try {
            const d = await api.get('/api/v1/i18n/color-blind-modes');
            const el = document.getElementById('i18n-colorblind');
            if (el) {
                el.classList.add('status-list');
                el.replaceChildren(...d.modes.map(m => panelBadge(m.mode)));
            }
        } catch (e) { toast(e.message, 'error'); }
    },

    async createProfile() {
        const el = document.getElementById('i18n-profile');
        const language = el?.dataset.language || 'en';
        const colorblind_mode = el?.dataset.colorblind || 'none';
        try {
            await api.post('/api/v1/i18n/profiles', { language, colorblind_mode, high_contrast: false, screen_reader: false });
            toast('Accessibility profile created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async runAudit() {
        const page_url = document.getElementById('i18n-audit')?.value.trim() || '/';
        const level = document.getElementById('i18n-level').value || 'AA';
        try {
            const d = await api.post('/api/v1/i18n/wcag-audit', { page_url, level });
            const result = d.passed ? panelBadge('PASS', 'green') : panelBadge('FAIL', 'red');
            const violations = d.violations || [];
            document.getElementById('i18n-results').replaceChildren(panelNode('div', 'card',
                panelHeading(`WCAG ${level} Audit`, result),
                panelNode('div', 'text-sm', 'Violations: ', panelNode('span', 'mono', violations.length)),
                ...violations.map(v => panelNode('div', 'text-sm text-muted', v.rule, ': ', v.description))));
        } catch (e) { toast(e.message, 'error'); }
    }
};
