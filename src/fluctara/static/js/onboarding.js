// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Onboarding Page

(function () {
    const form = document.getElementById('onboarding-form');
    const status = document.getElementById('onboarding-status');
    if (!form) return;

    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        status.textContent = 'Submitting...';
        const data = Object.fromEntries(new FormData(form).entries());
        try {
            await api.post('/api/v1/onboarding/process', {
                user_id: data.display_name || 'guest',
                goals: [data.goal],
                experience: data.experience,
            });
            status.textContent = 'Profile saved.';
            setTimeout(() => { window.location.href = '/static/index.html'; }, 800);
        } catch (err) {
            status.textContent = 'Error: ' + (err.message || err);
        }
    });
})();
