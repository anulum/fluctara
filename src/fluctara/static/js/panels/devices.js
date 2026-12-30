// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Device catalogue, capability discovery and account readings

(() => {
    'use strict';

    const field = name => document.getElementById('dev-' + name);
    const account = () => localStorage.getItem('fluctara_token');
    const devices = '/api/v1/devices/';
    const adapter = 'adapter_implemented_unqualified';
    const status = new Map([
        ['simulated_unqualified', 'Simulation'],
        [adapter, 'Adapter available · hardware unverified'],
        ['operator_access_required', 'Operator access required'],
        ['not_integrated', 'Not integrated'],
    ]);
    const providers = new Map([
        ['fitbit', 'google-health'], ['oura_ring', 'oura'], ['whoop_band', 'whoop'],
        ['withings', 'withings'], ['polar_h10', 'polar'], ['polar_verity', 'polar'],
    ]);
    let visit;
    let writing = false;

    function node(tag, text, style) {
        const element = document.createElement(tag);
        if (text !== undefined) element.textContent = text;
        if (style) element.className = style;
        return element;
    }

    function button(label, action, style = 'btn-primary') {
        const control = node('button', label, 'btn btn-sm ' + style);
        control.type = 'button';
        control.addEventListener('click', action);
        return control;
    }

    function source(label, address) {
        let url;
        try {
            url = new URL(address);
        } catch {
            return null;
        }
        if (url.protocol !== 'https:' || url.username || url.password) return null;
        const link = node('a', label);
        link.href = address;
        link.rel = 'noreferrer';
        return link;
    }

    function describe(profile, paths) {
        const notes = node('details');
        notes.append(node('summary', 'Access and requirements'));
        const list = node('ul');
        for (const path of paths) {
            const route = path.transport.replaceAll('_', ' ');
            const item = node('li', route + ' · ' + (status.get(path.status) || 'Unconfirmed'));
            item.append(node('p', path.requirement));
            list.append(item);
        }
        notes.append(list);
        if (!profile) return notes;
        const facts = node('dl');
        for (const [name, value] of [
            ['Interface', profile.protocol], ['Account', profile.account], ['Terms', profile.terms],
            ['Availability', profile.availability], ['Regions', profile.regions],
        ]) facts.append(node('dt', name), node('dd', value));
        notes.append(facts);
        const sources = node('ul');
        for (const [name, address] of Object.entries(profile.sources)) {
            const link = source(name, address);
            if (!link) continue;
            const item = node('li');
            item.append(link);
            sources.append(item);
        }
        notes.append(sources);
        return notes;
    }

    function support(board) {
        if (board.local_adapter) {
            return board.file_replay ? 'Local adapter and file replay' : 'Local adapter only';
        }
        return board.file_replay ? 'File replay only' : 'No local adapter or file replay';
    }

    function actions(here, card, model, paths) {
        const key = model.device_type;
        const provider = providers.get(key);
        if (provider && paths.some(p => p.transport === 'cloud_oauth' && p.status === adapter)) {
            const link = node('a', 'Import saved readings');
            link.href = '/static/' + provider + '.html';
            card.append(link);
        }
        if ((key === 'synthetic_hr' || key === 'synthetic_eeg') &&
                model.integration === 'simulated_unqualified') {
            card.append(button('Start simulation', () => write(here, 'connect', { device_type: key })));
        } else if (model.server_connectable === true &&
                paths.some(p => ['brainflow_local', 'lsl_local'].includes(p.transport) && p.status === adapter)) {
            const controls = node('div');
            controls.setAttribute('role', 'status');
            const find = button('Find discovered devices', () => discover(here, key, controls, find));
            card.append(find, controls);
        }
    }

    function normalise(text) {
        return text.toLowerCase().replace(/[_-]/g, ' ').trim().replace(/\s+/g, ' ');
    }

    function showMatches(here) {
        if (!current(here)) return;
        cancelDiscovery(here);
        const query = normalise(field('filter').value);
        const id = /^(?:id|board|#)?\s*(\d+)$/i.exec(field('filter').value.trim());
        const words = query.split(' ');
        let models = 0;
        let formats = 0;
        for (const entry of here.index) {
            const visible = id ? entry.id === Number(id[1]) : words.every(w => entry.text.includes(w));
            entry.element.hidden = !visible;
            if (!visible) continue;
            if (entry.format) formats++;
            else models++;
        }
        field('recordings').hidden = formats === 0;
        const deviceCount = models === 1 ? '1 device' : models + ' devices';
        const layoutCount = formats === 1 ? '1 board layout' : formats + ' board layouts';
        field('count').textContent = models || formats
            ? deviceCount + ' · ' + layoutCount
            : 'No matches. Try another name or clear the search.';
    }

    function indexGuide(here, guide) {
        const profiles = new Map();
        const boards = new Map();
        if (guide?.schema === 'fluctara.device-reference.v1') {
            const ref = source('BrainFlow ' + guide.brainflow.version, guide.brainflow.source);
            field('reviewed').textContent = 'References checked ' + guide.checked_on;
            if (ref) field('reviewed').append(' · ', ref);
            for (const profile of guide.profiles) {
                for (const key of profile.devices) profiles.set(key, profile);
            }
            for (const board of guide.brainflow.boards) {
                boards.set(board.device_type, board);
                const title = 'ID ' + board.board_id + ' · ' + board.display_name;
                const item = node('li', title + ' · ' + support(board));
                const text = normalise(board.display_name + ' ' + (board.device_type || ''));
                here.index.push({ element: item, id: board.board_id, text, format: true });
                field('layouts').append(item);
            }
        }
        return { profiles, boards };
    }

    async function catalogue(here) {
        try {
            const data = await api.get(devices + 'catalog');
            if (!current(here)) return;
            const { profiles, boards } = indexGuide(here, data.reference);
            const grid = document.createDocumentFragment();
            for (const model of data.devices) {
                const key = model.device_type;
                const paths = model.paths || [];
                const board = boards.get(key);
                const profile = profiles.get(key);
                const card = node('article', undefined, 'protocol-card');
                card.dataset.type = key;
                const rate = model.sample_rate > 0 ? ' · ' + model.sample_rate + ' Hz' : '';
                card.append(node('h3', model.display_name), node('p', model.category + rate, 'meta'),
                    node('p', status.get(model.integration) || 'Unconfirmed'));
                if (board) card.append(node('p', 'ID ' + board.board_id + ' · ' + support(board), 'dev-label'));
                card.append(describe(profile, paths));
                actions(here, card, model, paths);
                const text = normalise([key, model.display_name, model.category, board?.display_name,
                    ...paths.map(path => path.transport)].join(' '));
                here.index.push({ element: card, id: board?.board_id, text });
                grid.append(card);
            }
            field('catalog').replaceChildren(grid);
            showMatches(here);
        } catch {
            if (current(here)) field('count').textContent = 'Could not load the catalog. Reopen Devices to retry.';
        }
    }

    const serial = new Set([
        'openbci_cyton', 'openbci_cyton_daisy', 'openbci_ganglion', 'freeeeg32', 'freeeeg128',
        'ironbci_32', 'muse_s_bled', 'muse_2_bled', 'muse_2016_bled', 'brainbit_bled',
        'neuropawn_knight', 'neuropawn_knight_imu', 'shimmer3_gsr_plus',
    ]);
    const paired = new Set([
        'openbci_ganglion_native', 'mentalab_explore_4', 'mentalab_explore_8',
        'mentalab_explore_plus_8', 'mentalab_explore_plus_32',
    ]);

    function endpoint(form, type) {
        const address = paired.has(type) || type === 'enophone';
        const stream = type === 'lsl_stream';
        if (!address && !stream && !serial.has(type)) return;
        const input = node('input');
        input.type = 'text';
        input.name = stream ? 'lsl_stream_name' : address ? 'mac_address' : 'serial_port';
        input.autocomplete = 'off';
        input.spellcheck = false;
        input.required = !stream && type !== 'enophone';
        const label = node('label', stream ? 'EEG outlet name (optional)' : 'Server serial port');
        if (address) {
            input.pattern = '(?:[A-Fa-f0-9]{2}:){5}[A-Fa-f0-9]{2}';
            input.placeholder = '00:11:22:33:44:55';
            label.textContent = 'Bluetooth address' + (input.required ? '' : ' (optional)');
        } else if (input.required) input.pattern = '.*\\S.*';
        label.append(input);
        form.append(label);
    }

    function sourceForm(here, type, matches, controls) {
        const label = node('label', 'Discovered device');
        const select = node('select');
        for (const item of matches) {
            const name = item.identity.model_name || item.descriptor_id;
            const option = node('option', name + ' (' + item.state + ')');
            option.value = item.descriptor_id;
            select.append(option);
        }
        label.append(select);
        const form = node('form');
        controls.replaceChildren(label, form);
        function choose() {
            const match = matches[select.selectedIndex];
            form.replaceChildren();
            endpoint(form, type);
            const approval = node('input');
            approval.type = 'checkbox';
            if (match.identity.unknown_device) {
                approval.required = true;
                const warning = node('label');
                warning.append(approval, ' Use this unrecognised device without qualification');
                form.append(warning);
            }
            const submit = node('button', 'Connect device', 'btn btn-sm btn-primary');
            submit.type = 'submit';
            form.append(submit);
            form.onsubmit = event => {
                event.preventDefault();
                if (here.discovery?.controls !== controls) return;
                const body = {
                    device_type: type,
                    discovery_device_id: match.descriptor_id,
                    allow_unqualified_device: approval.checked,
                };
                const input = form.querySelector('input[name]');
                if (input && input.value.trim()) body[input.name] = input.value.trim();
                write(here, 'connect', body);
            };
        }
        select.addEventListener('change', choose);
        choose();
        select.focus();
    }

    function cancelDiscovery(here) {
        if (!here.discovery) return;
        here.discovery.controls.replaceChildren();
        here.discovery.find.disabled = false;
        here.discovery = null;
    }

    async function discover(here, type, controls, find) {
        if (!current(here)) return;
        cancelDiscovery(here);
        const request = { controls, find };
        here.discovery = request;
        find.disabled = true;
        controls.textContent = 'Checking discovered devices…';
        try {
            const list = await api.get('/api/v1/capabilities/devices');
            if (!current(here) || here.discovery !== request) return;
            const matches = list.filter(entry => entry.identity.catalogue_type === type &&
                (entry.state === 'present' || entry.state === 'degraded'));
            if (matches.length) sourceForm(here, type, matches, controls);
            else controls.textContent = 'No matching device. Attach it to the server and run discovery first.';
        } catch {
            if (current(here) && here.discovery === request) controls.textContent = 'Discovery failed. Try again.';
        } finally {
            if (current(here) && here.discovery === request) find.disabled = false;
        }
    }

    function renderConnections(here, connections) {
        const target = field('connections');
        for (const [id, row] of here.rows) {
            if (connections.has(id)) continue;
            row.box.remove();
            here.rows.delete(id);
        }
        if (!here.rows.size) target.textContent = connections.size ? '' : 'No devices connected';
        for (const [id, item] of connections) {
            if (!here.rows.has(id)) {
                const box = node('div', undefined, 'dev-row flex-between');
                const summary = node('p');
                const stop = button('Disconnect', () => write(here, 'disconnect', { device_id: id }), 'btn-danger');
                box.append(summary, stop);
                here.rows.set(id, { box, summary });
                target.append(box);
            }
            const name = item.display_name || item.device_type;
            const battery = Number.isFinite(item.battery_pct) ? ' · Battery ' + item.battery_pct + '%' : '';
            const kind = item.simulated ? 'Simulated' : 'Hardware unverified';
            here.rows.get(id).summary.textContent = [name, id.slice(0, 8), kind,
                item.samples_received + ' samples'].join(' · ') + battery;
        }
    }

    // An HR generator also emits ticks between beats. Keep the bounded signal
    // summary, never a number from a previous tick or a different connection.
    function reading(kind, count, data) {
        if (kind === 'rr') {
            const ms = data?.hr_rr_ms;
            return Number.isFinite(ms) && ms > 0 ? 'R–R ' + ms.toFixed(0) + ' ms' : 'R–R received';
        }
        const title = kind.toUpperCase() + ' · ' + count + ' ch';
        const samples = data?.eeg_channels?.[0];
        if (kind !== 'eeg' || !Array.isArray(samples)) return title;
        const tail = samples.slice(-3).filter(Number.isFinite).map(n => n.toFixed(1));
        return tail.length ? title + ' · first channel [' + tail.join(', ') + ']' : title;
    }

    function clearReadings(here) {
        here.expiries.forEach(timer => clearTimeout(timer));
        here.expiries.length = 0;
        field('live-data').replaceChildren();
    }

    function showReadings(here, connections, data, start) {
        clearReadings(here);
        const rows = document.createDocumentFragment();
        for (const [id, item] of connections) {
            const frame = data?.device_id === id ? data : null;
            for (const [kind, signal] of Object.entries(item.recent_signals || {})) {
                const remaining = signal.remaining_ms - (performance.now() - start);
                if (!(remaining > 0 && signal.channels > 0)) continue;
                const flag = item.simulated || signal.simulated ? ' · Simulated' : '';
                const row = node('p', id.slice(0, 8) + flag + ' · ' + reading(kind, signal.channels, frame));
                rows.append(row);
                // The expiry of one signal must not blank a still-current reading on another.
                here.expiries.push(setTimeout(() => row.remove(), Math.ceil(remaining)));
            }
        }
        field('live-data').append(rows);
    }

    async function refresh(here) {
        if (!current(here) || writing || here.reading) return;
        clearTimeout(here.poll);
        const start = performance.now();
        const request = {};
        here.reading = request;
        const active = () => current(here) && here.reading === request;
        try {
            const response = await api.get(devices + 'status');
            if (!active()) return;
            const connections = new Map(Object.entries(response.connections));
            field('problem').textContent = '';
            renderConnections(here, connections);
            showReadings(here, connections, null, start);
            if (!connections.size) return;
            const data = await api.get(devices + 'data').catch(() => null);
            if (!active()) return;
            if (data) showReadings(here, connections, data, start);
            else field('problem').textContent = 'Only connection status is available. Waiting for a sample.';
        } catch {
            if (active()) {
                clearReadings(here);
                field('problem').textContent = 'Status may be out of date. Refresh to check the server.';
            }
        } finally {
            if (active()) {
                here.reading = null;
                if (here.rows.size) here.poll = setTimeout(() => refresh(here), 1500);
            }
        }
    }

    async function write(here, operation, body) {
        if (!current(here) || writing) return;
        writing = true;
        here.reading = null;
        clearTimeout(here.poll);
        cancelDiscovery(here);
        clearReadings(here);
        field('message').textContent = operation === 'connect' ? 'Connecting…' : 'Disconnecting…';
        try {
            await api.post(devices + operation, body);
            if (current(here)) field('message').textContent = operation === 'connect' ? 'Connected.' : 'Disconnected.';
        } catch (failure) {
            if (!current(here)) return;
            const message = field('message');
            if (operation === 'connect' && failure.status === 402) {
                message.textContent = 'Connection refused. Check your plan and the number of devices already connected.';
            } else if (operation === 'connect' && failure.status === 403) {
                message.textContent = 'Connection refused. Check your privacy choices for device data.';
            } else {
                message.textContent = 'Change not confirmed. Check your account, device access and server status.';
            }
        } finally {
            writing = false;
            if (visit) refresh(visit);
        }
    }

    function deactivate(message = '') {
        if (visit) {
            clearTimeout(visit.poll);
            clearReadings(visit);
            cancelDiscovery(visit);
            visit = null;
        }
        for (const name of ['connections', 'reviewed', 'catalog', 'count', 'layouts', 'problem']) {
            field(name).replaceChildren();
        }
        field('message').textContent = message;
        field('filter').value = '';
        field('recordings').open = false;
        field('recordings').hidden = true;
    }

    function current(here) {
        if (!here || visit !== here) return false;
        if (here.account === account()) return true;
        deactivate('Account changed. Reopen Devices.');
        return false;
    }

    function activate() {
        deactivate();
        visit = { account: account(), rows: new Map(), index: [], expiries: [] };
        field('count').textContent = 'Loading catalog…';
        catalogue(visit);
        refresh(visit);
    }

    window.devicesPanel = { activate, deactivate };
    field('filter').addEventListener('input', () => showMatches(visit));
    field('refresh').addEventListener('click', () => refresh(visit));
    window.addEventListener('auth-expired', () => deactivate());
    window.addEventListener('pagehide', () => deactivate());
    window.addEventListener('pageshow', event => {
        if (event.persisted && document.getElementById('panel-devices').classList.contains('active')) activate();
    });
    window.addEventListener('storage', event => {
        if (event.key === 'fluctara_token' || event.key === null) deactivate('Account changed. Reopen Devices.');
    });
    if (typeof BroadcastChannel !== 'undefined') {
        const channel = new BroadcastChannel('fluctara:privacy-withdrawal');
        channel.onmessage = event => {
            if (['PUR-DEVICE', 'PUR-BIOMETRIC'].includes(event.data)) deactivate('Access changed. Reopen Devices.');
        };
    }
})();
