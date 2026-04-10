// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Knowledge Atlas Page

(function () {
    const search = document.getElementById('atlas-search');
    const graph = document.getElementById('atlas-graph');
    const detail = document.getElementById('atlas-detail');
    if (!search) return;

    let timer = null;
    search.addEventListener('input', () => {
        clearTimeout(timer);
        timer = setTimeout(async () => {
            const q = search.value.trim();
            if (!q) {
                graph.innerHTML = '';
                return;
            }
            try {
                const res = await api.get(`/api/v1/protocolgen/templates?query=${encodeURIComponent(q)}`);
                renderResults(res);
            } catch (err) {
                graph.textContent = 'Search failed: ' + (err.message || err);
            }
        }, 250);
    });

    function renderResults(res) {
        graph.innerHTML = '';
        const items = res.templates || res.items || res.results || [];
        for (const item of items) {
            const node = document.createElement('div');
            node.className = 'atlas-node';
            node.textContent = item.name || item.title || item.id;
            node.onclick = () => {
                detail.innerHTML = `<h3>${node.textContent}</h3><pre>${JSON.stringify(item, null, 2)}</pre>`;
            };
            graph.appendChild(node);
        }
    }
})();
