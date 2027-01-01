// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Multi-person Session Page

(function () {
    const createBtn = document.getElementById('multiperson-create');
    const joinBtn = document.getElementById('multiperson-join-btn');
    const codeInput = document.getElementById('multiperson-join');
    const status = document.getElementById('multiperson-status');
    const grid = document.getElementById('multiperson-participants');

    function renderParticipants(participants) {
        if (!grid) return;
        grid.replaceChildren();
        for (const p of participants || []) {
            const card = document.createElement('div');
            card.className = 'participant-card';
            card.textContent = p.name || p.id;
            grid.appendChild(card);
        }
    }

    if (createBtn) {
        createBtn.addEventListener('click', async () => {
            try {
                const room = await api.post('/api/v1/sync/share', { name: 'Group Session' });
                status.textContent = 'Room created: ' + (room.id || room.protocol_id || 'OK');
            } catch (err) {
                status.textContent = 'Create failed: ' + (err.message || err);
            }
        });
    }
    if (joinBtn) {
        joinBtn.addEventListener('click', async () => {
            const code = codeInput.value.trim();
            if (!code) return;
            try {
                const res = await api.get(`/api/v1/sync/restore/${encodeURIComponent(code)}`);
                renderParticipants(res.participants || []);
                status.textContent = 'Joined room ' + code;
            } catch (err) {
                status.textContent = 'Join failed: ' + (err.message || err);
            }
        });
    }
})();
