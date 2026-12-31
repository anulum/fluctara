// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Reported sleep and dream records
window.sleepPanel = {
    generation: 0,
    journalRevision: 0,
    active: false,
    pending: new Set(),
    async activate() {
        this.active = true;
        this.generation += 1;
        await Promise.all([this.loadStages(), this.loadSessions()]);
    },
    deactivate() {
        this.active = false;
        this.generation += 1;
        this.clearJournal();
    },

    // Invalidate late replies before removing the displayed account's reports.
    clearJournal(message = '') {
        this.journalRevision += 1;
        for (const id of ['session-id', 'dream-id', 'rec-freq', 'deep', 'rem']) {
            document.getElementById('sleep-' + id).textContent = '--';
        }
        for (const id of ['target', 'current-stage', 'dream-proto']) {
            document.getElementById('sleep-' + id).selectedIndex = 0;
        }
        document.getElementById('sleep-duration').value = '';
        document.getElementById('sleep-score').textContent = 'Unavailable';
        document.getElementById('sleep-dream-status').textContent = '';
        document.getElementById('sleep-history').replaceChildren();
        document.getElementById('sleep-consent').textContent = message;
    },

    // A panel transition invalidates display updates, but cannot undo a server write.
    // Keep an in-flight operation locked until it settles; never retry an append.
    async perform(buttonId, action) {
        const recordButtons = ['sleep-start', 'sleep-stop', 'sleep-update'];
        const controls = recordButtons.includes(buttonId) ? recordButtons : [buttonId];
        const lock = recordButtons.includes(buttonId) ? 'sleep-record' : buttonId;
        if (this.pending.has(lock)) return;
        const generation = this.generation;
        const revision = this.journalRevision;
        const journal = buttonId !== 'sleep-clock' && buttonId !== 'sleep-stages';
        const current = () => generation === this.generation && (!journal || revision === this.journalRevision);
        this.pending.add(lock);
        for (const id of controls) document.getElementById(id).disabled = true;
        try {
            if (journal) {
                const decision = await api.post('/api/v1/privacy/processing/check', {
                    purpose: 'PUR-BIOMETRIC',
                    action: buttonId === 'sleep-history' ? 'use' : 'collect'
                });
                if (!current()) return;
                if (decision?.allowed !== true) {
                    this.clearJournal('Sleep and dream records require biometric consent. Manage your choice in Privacy.');
                    return;
                }
                document.getElementById('sleep-consent').textContent = '';
            }
            await action(current);
        } catch (error) {
            if (!current()) return;
            if (journal && ['privacy_choice_required', 'consent_cleanup_pending'].includes(error.code)) {
                this.clearJournal('Sleep and dream records are unavailable. Check your choice in Privacy.');
            } else {
                toast(error.message, 'error');
            }
        } finally {
            this.pending.delete(lock);
            for (const id of controls) document.getElementById(id).disabled = false;
            if (generation !== this.generation && this.active) {
                if (buttonId === 'sleep-stages') this.loadStages();
                if (buttonId === 'sleep-history') this.loadSessions();
            }
        }
    },

    async loadStages() {
        await this.perform('sleep-stages', async current => {
            const data = await api.get('/api/v1/sleep/stages');
            if (!current()) return;
            const element = document.getElementById('sleep-stages');
            element.replaceChildren();
            for (const [name, range] of Object.entries(data.stages)) {
                const badge = document.createElement('span');
                badge.className = 'badge badge-blue';
                badge.textContent = `${name.toUpperCase()} ${range.low_hz}–${range.high_hz} Hz`;
                element.append(badge);
            }
        });
    },

    async startSleep() {
        await this.perform('sleep-start', async current => {
            const target = document.getElementById('sleep-target').value;
            const data = await api.post(`/api/v1/sleep/sessions/start?target_stage=${encodeURIComponent(target)}`);
            if (!current()) return;
            document.getElementById('sleep-session-id').textContent = data.session_id;
            document.getElementById('sleep-score').textContent = 'Unavailable';
            document.getElementById('sleep-rec-freq').textContent = '--';
            document.getElementById('sleep-deep').textContent = '0 min (reported)';
            document.getElementById('sleep-rem').textContent = '0 min (reported)';
            toast('Reported record opened; no playback or detection started', 'success');
        });
    },

    async updateStage() {
        const sid = document.getElementById('sleep-session-id').textContent;
        if (!sid || sid === '--') { toast('Start a record first', 'warn'); return; }
        const input = document.getElementById('sleep-duration');
        if (!input.value || !input.checkValidity()) { toast('Enter reported minutes from 0 to 1440', 'warn'); return; }
        const stage = document.getElementById('sleep-current-stage').value;
        const minutes = Number(input.value);
        await this.perform('sleep-update', async current => {
            const data = await api.post(`/api/v1/sleep/sessions/${encodeURIComponent(sid)}/stage`, {
                stage, duration_min: minutes,
            });
            if (!current()) return;
            document.getElementById('sleep-rec-freq').textContent = `${data.recommended_frequency} Hz (editorial)`;
            document.getElementById('sleep-deep').textContent = `${data.total_deep_min} min (reported)`;
            document.getElementById('sleep-rem').textContent = `${data.total_rem_min} min (reported)`;
        });
    },

    async stopSleep() {
        const sid = document.getElementById('sleep-session-id').textContent;
        if (!sid || sid === '--') { toast('Start a record first', 'warn'); return; }
        await this.perform('sleep-stop', async current => {
            const data = await api.post(`/api/v1/sleep/sessions/${encodeURIComponent(sid)}/stop`);
            if (!current()) return;
            document.getElementById('sleep-score').textContent = data.sleep_score == null ? 'Unavailable' : String(data.sleep_score);
            toast('Reported record completed', 'success');
            await this.loadSessions();
        });
    },

    async loadSessions() {
        await this.perform('sleep-history', async current => {
            const data = await api.get('/api/v1/sleep/sessions?limit=10');
            if (!current()) return;
            const element = document.getElementById('sleep-history');
            element.replaceChildren();
            if (!data.sessions.length) { element.textContent = 'No reported records'; return; }
            const table = document.createElement('table');
            const header = table.createTHead().insertRow();
            for (const title of ['ID', 'Target label', 'Reported N3 min', 'Reported REM min', 'Measured score', 'Source']) {
                const cell = document.createElement('th');
                cell.textContent = title;
                header.append(cell);
            }
            const body = table.createTBody();
            for (const record of data.sessions) {
                const row = body.insertRow();
                for (const value of [record.session_id, record.target_stage ?? 'Unknown',
                    record.total_deep_min ?? 'Unknown', record.total_rem_min ?? 'Unknown',
                    record.sleep_score ?? 'Unavailable', record.measurement_source]) {
                    row.insertCell().textContent = String(value);
                }
            }
            element.append(table);
        });
    },

    async getCircadianRec() {
        const input = document.getElementById('sleep-hour');
        if (!input.value || !input.checkValidity()) { toast('Enter an hour from 0 to 23', 'warn'); return; }
        await this.perform('sleep-clock', async current => {
            const data = await api.get(`/api/v1/sleep/circadian/recommend?hour=${Number(input.value)}`);
            if (!current()) return;
            document.getElementById('sleep-circadian-rec').textContent =
                `Hour ${data.hour}: ${data.phase}; ${data.frequency} Hz (editorial). ${data.description} ` +
                `Inputs: ${data.profile_source}; rule: ${data.rule_id}. No automatic output.`;
        });
    },

    async startDream() {
        await this.perform('sleep-dream-start', async current => {
            const protocol = document.getElementById('sleep-dream-proto').value;
            const data = await api.post(`/api/v1/sleep/dreams/start?protocol=${encodeURIComponent(protocol)}`);
            if (!current()) return;
            document.getElementById('sleep-dream-id').textContent = data.session_id;
            document.getElementById('sleep-dream-status').textContent =
                `${data.measurement_source}; ${data.target_frequency} Hz (editorial). REM unmeasured; emitted cues: 0.`;
            toast('Journal intent recorded; no output emitted', 'success');
        });
    },
};

window.addEventListener('storage', event => {
    if (event.key === 'fluctara_token' || event.key === null) window.sleepPanel.clearJournal();
});

if (typeof BroadcastChannel !== 'undefined') {
    const channel = new BroadcastChannel('fluctara:privacy-withdrawal');
    channel.onmessage = event => {
        if (event.data === 'PUR-BIOMETRIC') window.sleepPanel.clearJournal('Biometric consent withdrawn.');
    };
}

// Bind through the external script; the existing CSP disallows inline handlers.
document.addEventListener('DOMContentLoaded', () => {
    for (const [id, method] of [['sleep-start', 'startSleep'], ['sleep-stop', 'stopSleep'],
        ['sleep-update', 'updateStage'], ['sleep-clock', 'getCircadianRec'],
        ['sleep-dream-start', 'startDream']]) {
        document.getElementById(id).addEventListener('click', () => window.sleepPanel[method]());
    }
    document.getElementById('sleep-open').addEventListener('click', () => showPanel('sleep'));
});
