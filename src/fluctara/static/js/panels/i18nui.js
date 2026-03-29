window.i18nuiPanel = {
    async activate() { await Promise.all([this.loadLanguages(), this.loadColorBlindModes()]); },
    deactivate() {},

    async loadLanguages() {
        try {
            const d = await api.get('/api/v1/i18n/languages');
            const el = document.getElementById('i18n-languages');
            if (!d.languages.length) { el.innerHTML = '<p class="text-muted">No languages configured</p>'; return; }
            el.innerHTML = d.languages.map(l => `<div class="card">
                <div class="flex-between">
                    <h4>${l.name} <span class="mono text-sm text-muted">${l.code}</span></h4>
                    <span class="badge ${l.dir === 'rtl' ? 'badge-red' : 'badge-blue'}">${l.dir.toUpperCase()}</span>
                </div>
                <div class="text-sm text-muted">Coverage: ${l.coverage || '—'}%</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadColorBlindModes() {
        try {
            const d = await api.get('/api/v1/i18n/color-blind-modes');
            const el = document.getElementById('i18n-colorblind');
            if (el) el.innerHTML = d.modes.map(m => `<span class="badge" style="margin:2px">${m.mode}</span>`).join('');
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
            document.getElementById('i18n-results').innerHTML = `<div class="card">
                <div class="flex-between"><h4>WCAG ${level} Audit</h4>
                    <span class="badge ${d.passed ? 'badge-green' : 'badge-red'}">${d.passed ? 'PASS' : 'FAIL'}</span></div>
                <div class="text-sm">Violations: <span class="mono">${d.violations?.length || 0}</span></div>
                ${(d.violations || []).map(v => `<div class="text-sm text-muted" style="margin-top:2px">${v.rule}: ${v.description}</div>`).join('')}
            </div>`;
        } catch (e) { toast(e.message, 'error'); }
    }
};
