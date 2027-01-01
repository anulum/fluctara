// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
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
        const cards = items.map(trend => {
            const card = document.createElement('div');
            card.className = 'trend-card';
            const title = document.createElement('h3');
            title.textContent = trend.metric;
            const value = document.createElement('div');
            value.className = 'trend-value';
            value.textContent = trend.current_value;
            const direction = document.createElement('div');
            direction.className = 'trend-direction';
            if (['improving', 'declining', 'stable'].includes(trend.direction)) {
                direction.classList.add('trend-' + trend.direction);
            }
            direction.textContent = `${trend.direction} ${trend.change_percent.toFixed(1)}%`;
            card.append(title, value, direction);
            return card;
        });
        trends.replaceChildren(...cards);
    }

    function renderAlerts(items) {
        alerts.replaceChildren(...items.map(alert => {
            const div = document.createElement('div');
            const severity = ['warning', 'critical'].includes(alert.severity) ? alert.severity : 'info';
            div.className = 'alert-item alert-' + severity;
            div.textContent = alert.message || alert.title || JSON.stringify(alert);
            return div;
        }));
    }

    loadDashboard();
})();
