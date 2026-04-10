// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lazarus Page

(function () {
    const status = document.getElementById('lazarus-status');
    document.querySelectorAll('[data-track]').forEach((btn) => {
        btn.addEventListener('click', async () => {
            const track = btn.dataset.track;
            status.textContent = 'Starting ' + track + '...';
            try {
                const res = await api.post('/api/v1/lazarus/session/start', { track_id: track });
                status.textContent = 'Started: ' + (res.session_id || track);
            } catch (err) {
                status.textContent = 'Start failed: ' + (err.message || err);
            }
        });
    });
})();
