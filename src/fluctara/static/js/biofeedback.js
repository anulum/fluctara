// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Biofeedback Page

(function () {
    const status = document.getElementById('biofeedback-status');
    const cards = document.querySelectorAll('[data-metric]');
    if (cards.length === 0) return;

    function updateMetric(name, value) {
        cards.forEach((el) => {
            if (el.dataset.metric === name) {
                el.textContent = typeof value === 'number' ? value.toFixed(2) : value;
            }
        });
    }

    async function pollSnapshot() {
        try {
            const snap = await api.get('/api/v1/biometrics/snapshot');
            updateMetric('hrv_rmssd', snap.hrv_rmssd ?? '--');
            updateMetric('coherence', snap.coherence ?? '--');
            updateMetric('stress_level', snap.stress_level ?? '--');
            updateMetric('dominant_band', snap.dominant_band ?? '--');
            status.textContent = 'Live';
        } catch (err) {
            status.textContent = 'Offline';
        }
    }

    pollSnapshot();
    setInterval(pollSnapshot, 2000);
})();
