// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Knowledge Atlas Page

(function () {
    const search = document.getElementById('atlas-search');
    const graph = document.getElementById('atlas-graph');
    const detail = document.getElementById('atlas-detail');
    if (!search) return;

    let timer;
    let revision = 0;
    search.addEventListener('input', () => {
        clearTimeout(timer);
        const request = ++revision;
        const query = search.value.trim().toLowerCase();
        graph.replaceChildren();
        detail.replaceChildren();
        if (!query) return;
        timer = setTimeout(async () => {
            try {
                // Templates support an exact goal filter. This page searches free text.
                const res = await api.get('/api/v1/protocolgen/templates');
                if (request !== revision) return;
                const items = res.templates || res.items || res.results || [];
                renderResults(items.filter(item => JSON.stringify(item).toLowerCase().includes(query)));
            } catch (err) {
                if (request === revision) graph.textContent = 'Search failed: ' + (err.message || err);
            }
        }, 250);
    });

    function renderResults(items) {
        const results = document.createDocumentFragment();
        for (const item of items) {
            const node = document.createElement('button');
            node.type = 'button';
            node.className = 'atlas-node';
            node.textContent = item.name || item.title || item.template_id || item.id;
            node.addEventListener('click', () => {
                const title = document.createElement('h3');
                title.textContent = node.textContent;
                const record = document.createElement('pre');
                record.textContent = JSON.stringify(item, null, 2);
                detail.replaceChildren(title, record);
            });
            results.append(node);
        }
        graph.replaceChildren(items.length ? results : 'No matching templates.');
    }
})();
