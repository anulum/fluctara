// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Biofeedback Page
//
// Every value on this page comes from the caller's own buffered R-R intervals through
// /api/v1/biometrics/hrv/analyze. The page used to poll a biometrics route that does not
// exist, so it answered "Offline" twice a second and no card ever filled. Feed intervals
// with POST /api/v1/biometrics/hrv/add; until enough have arrived the route says so and
// this page reports how many it holds.

(function () {
    const status = document.getElementById('biofeedback-status');
    const cards = document.querySelectorAll('[data-metric]');
    if (cards.length === 0) return;

    const PLACEHOLDER = '--';

    function updateMetric(name, value) {
        cards.forEach((el) => {
            if (el.dataset.metric === name) {
                el.textContent = typeof value === 'number' ? value.toFixed(2) : value;
            }
        });
    }

    function clearMetrics() {
        updateMetric('hrv_rmssd', PLACEHOLDER);
        updateMetric('coherence_score', PLACEHOLDER);
        updateMetric('stress_index', PLACEHOLDER);
        updateMetric('autonomic_state', PLACEHOLDER);
    }

    async function pollHrv() {
        try {
            const hrv = await api.get('/api/v1/biometrics/hrv/analyze');
            if (hrv.status === 'insufficient_data') {
                clearMetrics();
                status.textContent =
                    'Waiting for R-R intervals — ' + hrv.buffer_len + ' buffered so far';
                return;
            }
            updateMetric('hrv_rmssd', hrv.rmssd_ms);
            updateMetric('coherence_score', hrv.coherence_score);
            updateMetric('stress_index', hrv.stress_index);
            updateMetric('autonomic_state', hrv.state);
            status.textContent = 'From your buffered R-R intervals';
        } catch (err) {
            clearMetrics();
            status.textContent = 'Could not read your HRV buffer';
        }
    }

    pollHrv();
    setInterval(pollHrv, 2000);
})();
