// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SDK organisation licensing

window.sdkadminPanel = (() => {
    const root = '/api/v1/sdk/organizations';
    const register = document.getElementById('sdk-register');
    const list = document.getElementById('sdk-orgs');
    const status = document.getElementById('sdk-status');
    const template = document.getElementById('sdk-organization');
    const tiers = document.getElementById('sdk-tier');
    let generation = 0;

    /** Render persisted fields as text and bind the licence to this exact organisation. */
    function card(org) {
        const node = template.content.firstElementChild.cloneNode(true);
        node.querySelector('h4').textContent = org.name;
        node.querySelector('p').textContent = org.contact_email;
        node.querySelector('code').textContent = org.org_id;
        const form = node.querySelector('form');
        form.elements.tier.append(...Array.from(tiers.options, option => option.cloneNode(true)));
        form.addEventListener('submit', event => {
            event.preventDefault();
            const tier = form.elements.tier.value;
            const path = root + '/' + encodeURIComponent(org.org_id) +
                '/license/upgrade?tier=' + encodeURIComponent(tier);
            submit(form, path, undefined, 'License replaced for ' + org.name + ' (' + tier + ').');
        });
        return node;
    }

    /** Keep a completed write distinct from a failed list refresh. */
    async function load() {
        const version = ++generation;
        list.textContent = 'Loading organizations…';
        try {
            const {organizations} = await api.get(root);
            if (version !== generation) return;
            list.replaceChildren(...organizations.map(card));
            if (!organizations.length) list.textContent = 'No organizations';
        } catch {
            if (version === generation) list.textContent = 'Cannot load organizations. Reopen SDK Admin to retry.';
        }
    }

    /** Lock both registration and licence controls while the server processes a single write. */
    async function submit(form, path, payload, message) {
        const version = generation;
        register.inert = list.inert = true;
        status.textContent = 'Saving…';
        try {
            await api.post(path, payload);
            if (version !== generation) return;
            form.reset();
            status.textContent = message;
            await load();
        } catch {
            if (version === generation) status.textContent = 'Save could not be confirmed. Check the organization before retrying.';
        } finally {
            register.inert = list.inert = false;
        }
    }

    register.addEventListener('submit', event => {
        event.preventDefault();
        const data = Object.fromEntries(new FormData(register));
        submit(register, root, data, 'Registered ' + data.name + ' (' + data.tier + ').');
    });

    return {
        activate: load,
        /** Discard previous account data and invalidate any outstanding responses. */
        deactivate() {
            generation++;
            list.replaceChildren();
            status.textContent = '';
            register.reset();
        },
    };
})();
