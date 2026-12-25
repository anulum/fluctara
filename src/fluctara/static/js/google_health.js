// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Tracker account linking
'use strict';

(async function () {
    const byId = id => document.getElementById(id);
    const query = new URLSearchParams(location.search);
    history.replaceState(null, '', location.pathname);
    const root = '/api/v1/health-data';
    const providers = new Map([
        [undefined, {
            source: 'google_health', route: '/google-health', provider: 'Google', name: 'Google Health',
            origin: 'https://accounts.google.com'
        }],
        ['polar', {
            source: 'polar', route: '/polar', provider: 'Polar', name: 'Polar',
            origin: 'https://flow.polar.com', authorizationPath: '/oauth2/authorization'
        }],
        ['oura', {
            source: 'oura', route: '/oura', provider: 'Oura', name: 'Oura',
            origin: 'https://cloud.ouraring.com'
        }],
        ['whoop', {
            source: 'whoop', route: '/whoop', provider: 'WHOOP', name: 'WHOOP',
            origin: 'https://api.prod.whoop.com'
        }],
        ['withings', {
            source: 'withings', route: '/withings', provider: 'Withings', name: 'Withings',
            origin: 'https://account.withings.com',
            disconnectNotice: ' To revoke access, unlink Fluctara in the Withings app.'
        }]
    ]);
    const config = providers.get(document.querySelector('main').dataset.provider);
    if (!config) {
        byId('status').textContent = 'Unknown tracker provider. Return to settings.';
        return;
    }
    const {source, route, provider, name, origin} = config;
    const connector = root + route;
    const status = byId('status');
    const link = byId('link');
    const sync = byId('sync');
    const labels = new Map(Array.from(link.elements.scope, item =>
        [item.value, item.parentElement.textContent.trim()]));
    const describe = grant => grant.scope.map(type => labels.get(type) || type).join(', ');

    async function send(path, method = 'GET', payload) {
        const headers = authHeaders();
        const csrf = document.cookie.split('; ').find(part => part.startsWith('fl_csrf='));
        if (csrf) headers['X-CSRF-Token'] = csrf.slice('fl_csrf='.length);
        const response = await fetch(path, {
            method, headers, body: JSON.stringify(payload), redirect: 'error',
            credentials: 'same-origin', cache: 'no-store', referrerPolicy: 'no-referrer'
        });
        if (!response.ok) throw new Error(String(response.status));
        return response.json();
    }

    async function update() {
        const result = await send(root + '/consents');
        const grants = result.consents.filter(row => row.source === source && !row.revoked_at);
        const permissions = byId('permissions');
        permissions.replaceChildren();
        for (const grant of grants) {
            const row = document.createElement('p');
            row.textContent = describe(grant) + ' · ' + new Date(grant.granted_at).toLocaleString() + ' ';
            const withdraw = document.createElement('button');
            withdraw.textContent = 'Withdraw permission';
            withdraw.className = 'btn btn-secondary';
            withdraw.onclick = () => run(async () => {
                await send(root + '/consents/' + encodeURIComponent(grant.id), 'DELETE');
                status.textContent = 'Permission withdrawn. Earlier readings are still in the tracker.';
            });
            row.append(withdraw);
            permissions.append(row);
        }
        if (!grants.length) permissions.textContent = 'No active import permissions.';
        const account = await send(connector + '/connection');
        link.hidden = Boolean(account);
        byId('connected').hidden = !account;
        if (account) {
            const grant = grants.find(item => item.id === account.consent_id);
            sync.hidden = !grant;
            byId('selection').textContent = grant ? describe(grant) :
                'Permission withdrawn. Disconnect before linking again.';
        }
    }

    let busy = false;
    async function run(action) {
        if (busy) return;
        busy = true;
        document.querySelector('main').inert = true;
        status.textContent = 'Checking your connection…';
        let failure;
        try {
            await action();
        } catch (error) {
            failure = error;
        }
        try {
            await update();
            if (failure) throw failure;
        } catch (error) {
            byId('signin').hidden = error.message !== '401';
            status.textContent = ({
                '401': 'Sign in to Fluctara and start again.',
                '501': name + ' is not configured on this server.',
                '409': provider + ' or tracker limit reached. Remove readings before syncing again.',
                '502': provider + ' could not confirm the request. Check your account permissions.'
            })[error.message] || 'The request failed. Check your permissions and reload this page.';
        } finally {
            document.querySelector('main').inert = false;
            busy = false;
        }
    }

    link.onsubmit = event => {
        event.preventDefault();
        const scope = new FormData(link).getAll('scope');
        if (!scope.length) {
            status.textContent = 'Select at least one reading.';
            return;
        }
        run(async () => {
            const grant = await send(root + '/consents', 'POST', {source, scope});
            const result = await send(connector + '/authorize', 'POST', {consent_id: grant.id});
            const target = new URL(result.authorization_url);
            if (target.origin !== origin) throw new Error();
            if (config.authorizationPath && target.pathname !== config.authorizationPath) throw new Error();
            location.assign(target.href);
        });
    };
    sync.onclick = () => run(async () => {
        const result = await send(connector + '/sync', 'POST');
        status.textContent = result.processed + ' readings processed, including repeats. ' +
            result.skipped + ' skipped due to deletion, consent dates or tracker limits. ' +
            (result.has_more ? 'Sync again to continue.' : 'Sync complete.');
    });
    byId('disconnect').onclick = () => run(async () => {
        await send(connector + '/connection', 'DELETE');
        status.textContent = 'Disconnected. Earlier readings remain in your tracker.' +
            (config.disconnectNotice || '');
    });
    await run(async () => {
        if (!query.size) {
            status.textContent = '';
            return;
        }
        if (query.has('error') || query.getAll('code').length !== 1 || query.getAll('state').length !== 1) {
            status.textContent = provider + ' authorization was not completed. Review your permissions below.';
            return;
        }
        await send(connector + '/callback', 'POST', {state: query.get('state'), code: query.get('code')});
        status.textContent = name + ' connected. Choose Sync readings to import.';
    });
})();
