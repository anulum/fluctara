// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Biometric Dashboard Page

(function () {
    const trends = document.getElementById('biometric-trends');
    const alerts = document.getElementById('biometric-alerts');
    const status = document.getElementById('biometric-status');
    const tabs = document.querySelectorAll('.bt-tab');
    if (!trends) return;

    let currentWindow = '24h';

    tabs.forEach((tab) => {
        tab.addEventListener('click', () => {
            tabs.forEach((t) => t.classList.remove('active'));
            tab.classList.add('active');
            currentWindow = tab.dataset.window;
            loadDashboard();
        });
    });

    async function loadDashboard() {
        status.textContent = 'Loading ' + currentWindow + '...';
        try {
            const data = await api.get(`/api/v3/monitor/dashboard?window=${currentWindow}`);
            renderTrends(data.trends || []);
            renderAlerts(data.alerts || []);
            status.textContent = 'Updated';
        } catch (err) {
            status.textContent = 'Failed: ' + (err.message || err);
        }
    }

    function renderTrends(items) {
        trends.innerHTML = '';
        for (const t of items) {
            const card = document.createElement('div');
            card.className = 'trend-card';
            card.innerHTML = `<h3>${t.metric}</h3>
                <div class="trend-value">${t.current_value}</div>
                <div class="trend-direction trend-${t.direction}">${t.direction} ${t.change_percent.toFixed(1)}%</div>`;
            trends.appendChild(card);
        }
    }

    function renderAlerts(items) {
        alerts.innerHTML = '';
        for (const a of items) {
            const div = document.createElement('div');
            div.className = 'alert-item alert-' + (a.severity || 'info');
            div.textContent = a.message || a.title || JSON.stringify(a);
            alerts.appendChild(div);
        }
    }

    loadDashboard();
})();
