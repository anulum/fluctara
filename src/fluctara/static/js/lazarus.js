// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lazarus Page

(function () {
    const root = '/api/v1/lazarus';
    const target = document.getElementById('target');
    const status = document.getElementById('lazarus-status');
    const start = document.getElementById('start');
    const step = document.getElementById('step');
    const stop = document.getElementById('stop');
    const refresh = document.getElementById('refresh');

    async function sync(action, body) {
        for (const control of [start, step, stop, refresh, target]) control.disabled = true;
        status.textContent = 'Reading session…';
        try {
            let message = 'Ready to start.';
            if (action) {
                const result = await api.post(root + '/sessions/' + action, body);
                if (result.error) message = 'No active simulation. Check the current session.';
                if (result.final_phi !== undefined) {
                    message = 'Stopped. Final coherence ' + result.final_phi.toFixed(4);
                }
            }
            if (!target.options.length) {
                const { targets } = await api.get(root + '/targets');
                for (const id of targets) target.add(new Option(id.replaceAll('_', ' '), id));
                target.value = 'stress_reduction';
            }
            const session = await api.get(root + '/session');
            if (session.active) {
                target.value = session.target;
                message = 'Active · Simulated coherence ' + session.phi.toFixed(4);
            }
            start.disabled = target.disabled = session.active;
            step.disabled = stop.disabled = !session.active;
            status.textContent = message;
        } catch {
            status.textContent = 'Session unconfirmed. Check your connection and sign in, then refresh.';
        } finally {
            refresh.disabled = false;
        }
    }

    start.addEventListener('click', () => sync('start', { target: target.value }));
    step.addEventListener('click', () => sync('update', { dt: 0.01 }));
    stop.addEventListener('click', () => sync('stop'));
    refresh.addEventListener('click', () => sync());
    sync();
})();
