// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Compliance summary and saved reports

window.reportingPanel = {
    async activate() { await this.loadDashboard(); await this.listReports(); },
    deactivate() {},

    async loadDashboard() {
        try {
            const d = await api.get('/api/v1/reporting/dashboard');
            const el = document.getElementById('rpt-dashboard');
            const score = d.compliance_score || 0;
            const colour = score >= 80 ? 'var(--accent-green)'
                : score >= 50 ? 'var(--accent-amber)' : 'var(--accent-red)';
            const value = panelNode('span', 'mono score', score, '%');
            value.style.color = colour;
            const counts = panelNode('div', 'grid-3 spaced',
                panelNode('div', '', panelBadge((d.checks_passed || 0) + ' passed', 'green')),
                panelNode('div', '', panelBadge((d.checks_failed || 0) + ' failed', 'red')),
                panelNode('div', '', panelBadge((d.checks_warning || 0) + ' warnings', 'amber')));
            el.replaceChildren(panelNode('div', 'card', panelHeading('Compliance', value),
                panelProgress(score, colour), counts));
        } catch (e) { toast(e.message, 'error'); }
    },

    async generateReport() {
        const report_type = document.getElementById('rpt-type').value;
        const title = document.getElementById('rpt-title').value.trim();
        const template_key = report_type;
        if (!title) { toast('Title required', 'warn'); return; }
        try {
            await api.post('/api/v1/reporting/reports', { report_type, title, template_key });
            toast('Report generated', 'success');
            await this.listReports();
        } catch (e) { toast(e.message, 'error'); }
    },

    async listReports() {
        try {
            const d = await api.get('/api/v1/reporting/reports');
            const el = document.getElementById('rpt-reports');
            const reports = d.reports || [];
            replacePanelList(el, reports.map(r => panelNode('div', 'card',
                panelHeading(r.title, panelBadge(r.report_type, 'blue')),
                panelNode('div', 'text-sm text-muted', r.status || 'complete', ' · ',
                    new Date(r.created_at).toLocaleString()))), 'No reports');
        } catch (e) { toast(e.message, 'error'); }
    }
};
