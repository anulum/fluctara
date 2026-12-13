window.datacollectionPanel = {
    async activate() { await this.loadConsents(); },
    deactivate() {},

    async grantConsent() {
        const purpose = document.getElementById('dc-purpose').value;
        try {
            await api.post('/api/v1/data/consent/grant', { purpose });
            toast(`Consent granted: ${purpose}`, 'success');
            await this.loadConsents();
        } catch (e) { toast(e.message, 'error'); }
    },

    async revokeConsent() {
        const purpose = document.getElementById('dc-purpose').value;
        try {
            await api.post('/api/v1/data/consent/revoke', { purpose });
            toast(`Consent revoked: ${purpose}`, 'info');
            await this.loadConsents();
        } catch (e) { toast(e.message, 'error'); }
    },

    async loadConsents() {
        const el = document.getElementById('dc-consents');
        el.replaceChildren();
        try {
            const { consents } = await api.get('/api/v1/data/consent');
            const rows = document.createDocumentFragment();
            for (const consent of consents) {
                const row = document.createElement('div');
                row.className = 'flex-between';
                const purpose = document.createElement('span');
                purpose.className = 'mono';
                purpose.textContent = consent.purpose;
                const status = document.createElement('span');
                status.className = consent.granted ? 'badge badge-green' : 'badge badge-red';
                status.textContent = consent.granted ? 'Granted' : 'Revoked';
                row.append(purpose, status);
                rows.append(row);
            }
            el.replaceChildren(consents.length ? rows : 'No consents recorded');
        } catch (e) { toast(e.message, 'error'); }
    },

    async submitReport() {
        try {
            const ratings = {};
            for (const name of ['mood', 'stress', 'energy']) {
                const field = document.getElementById('dc-' + name);
                if (!field.reportValidity()) return;
                ratings[name] = field.value === '' ? null : field.valueAsNumber;
            }
            await api.post('/api/v1/data/reports', {
                ...ratings,
                notes: document.getElementById('dc-notes').value,
            });
            toast('Report submitted', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async exportData() {
        try {
            const d = await api.get('/api/v1/data/export');
            const blob = new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url; a.download = `fluctara_export.json`; a.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
            toast('Data exported', 'success');
        } catch (e) { toast(e.message, 'error'); }
    },

    async deleteData() {
        if (!confirm('Delete your consents, outcomes, reports and data points? Minimal consent proofs remain for three years. This cannot be undone.')) return;
        try {
            await api.del('/api/v1/data/user');
            for (const name of ['mood', 'stress', 'energy', 'notes']) {
                document.getElementById('dc-' + name).value = '';
            }
            toast('Collection records deleted', 'info');
            await this.loadConsents();
        } catch (e) { toast(e.message, 'error'); }
    }
};

for (const action of ['grantConsent', 'revokeConsent', 'loadConsents', 'submitReport', 'exportData', 'deleteData']) {
    document.getElementById('dc-' + action).addEventListener('click', () => window.datacollectionPanel[action]());
}
