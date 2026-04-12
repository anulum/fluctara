// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Auth Portal

(function () {
    const form = document.getElementById('auth-form');
    const status = document.getElementById('auth-status');
    if (!form) return;

    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        status.textContent = 'Signing in...';
        const data = Object.fromEntries(new FormData(form).entries());
        try {
            const res = await api.post('/api/v1/auth/login', data);
            if (res && res.token) {
                localStorage.setItem('fluctara_token', res.token);
                status.textContent = 'Signed in.';
                setTimeout(() => { window.location.href = '/static/index.html'; }, 600);
            } else {
                status.textContent = 'Invalid credentials.';
            }
        } catch (err) {
            status.textContent = 'Error: ' + (err.message || err);
        }
    });
})();
