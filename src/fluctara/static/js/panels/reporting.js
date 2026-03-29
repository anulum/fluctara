window.reportingPanel = {
    async activate() { await this.loadDashboard(); await this.listReports(); },
    deactivate() {},

    async loadDashboard() {
        try {
            const d = await api.get('/api/v1/reporting/dashboard');
            const el = document.getElementById('rpt-dashboard');
            const score = d.compliance_score || 0;
            const color = score >= 80 ? 'var(--success)' : score >= 50 ? 'var(--warning)' : 'var(--danger)';
            el.innerHTML = `<div class="card">
                <div class="flex-between"><h4>Compliance</h4><span class="mono" style="font-size:1.5rem;color:${color}">${score}%</span></div>
                <div class="progress-bar"><div class="fill" style="width:${score}%;background:${color}"></div></div>
                <div class="grid-3" style="margin-top:var(--space-sm)">
                    <div><span class="badge badge-green">${d.checks_passed || 0} passed</span></div>
                    <div><span class="badge badge-red">${d.checks_failed || 0} failed</span></div>
                    <div><span class="badge badge-amber">${d.checks_warning || 0} warnings</span></div>
                </div>
            </div>`;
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
            if (!reports.length) { el.innerHTML = '<p class="text-muted">No reports</p>'; return; }
            el.innerHTML = reports.map(r => `<div class="card">
                <div class="flex-between"><h4>${r.title}</h4><span class="badge badge-blue">${r.report_type}</span></div>
                <div class="text-sm text-muted">${r.status || 'complete'} &middot; ${new Date(r.created_at).toLocaleString()}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    }
};
