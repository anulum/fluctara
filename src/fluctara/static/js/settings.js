// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Settings Page

(function () {
    const profileForm = document.getElementById('settings-profile');
    const audioForm = document.getElementById('settings-audio');

    if (profileForm) {
        profileForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const data = Object.fromEntries(new FormData(profileForm).entries());
            try {
                await api.post('/api/v1/profile/update', data);
            } catch (err) {
                console.warn('settings.profile failed:', err);
            }
        });
    }

    if (audioForm) {
        audioForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const data = Object.fromEntries(new FormData(audioForm).entries());
            try {
                await api.post('/api/v1/profile/audio', data);
            } catch (err) {
                console.warn('settings.audio failed:', err);
            }
        });
    }
})();
