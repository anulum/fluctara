window.datacollectionPanel = {
    async activate() {},
    deactivate() {},

    _uid() { return document.getElementById('dc-user-id').value || 'default'; },

    async grantConsent() {
        const purpose = document.getElementById('dc-purpose').value;
        try {
            await api.post('/api/v1/data/consent/grant', { user_id: this._uid(), purpose });
            toast(`Consent granted: ${purpose}`, 'success');
            await this.loadConsents();
        } catch (e) { toast(e.message, 'error'); }
    },

    async revokeConsent() {
        const purpose = document.getElementById('dc-purpose').value;
        try {
            await api.post('/api/v1/data/consent/revoke', { user_id: this._uid(), purpose });
            toast(`Consent revoked: ${purpose}`, 'info');
            await this.loadConsents();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadConsents() {
        try {
            const d = await api.get(`/api/v1/data/consent/${this._uid()}`);
            const el = document.getElementById('dc-consents');
            if (!d.consents.length) { el.innerHTML = '<p class="text-muted">No consents recorded</p>'; return; }
            el.innerHTML = d.consents.map(c => `<div class="flex-between" style="padding:4px 0;border-bottom:1px solid var(--border)">
                <span class="mono">${c.purpose}</span>
                <span class="badge ${c.granted ? 'badge-green' : 'badge-red'}">${c.granted ? 'Granted' : 'Revoked'}</span>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async submitReport() {
        try {
            const d = await api.post('/api/v1/data/reports', {
                user_id: this._uid(),
                mood: parseInt(document.getElementById('dc-mood').value) || null,
                stress: parseInt(document.getElementById('dc-stress').value) || null,
                energy: parseInt(document.getElementById('dc-energy').value) || null,
                notes: document.getElementById('dc-notes').value,
            });
            toast('Report submitted', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async exportData() {
        try {
            const d = await api.get(`/api/v1/data/export/${this._uid()}`);
            const blob = new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url; a.download = `fluctara_export_${this._uid()}.json`; a.click();
            toast('Data exported', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async deleteData() {
        if (!confirm('Delete all your data? This cannot be undone.')) return;
        try {
            const d = await api.del(`/api/v1/data/user/${this._uid()}`);
            toast(`Deleted: ${d.consents_deleted + d.outcomes_deleted + d.reports_deleted} records`, 'info');
        } catch (e) { toast(e.message, 'error'); }
    }
};
