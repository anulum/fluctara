// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Biometric Monitor Panel (Phase 6)
(() => {
    const root = '/api/v2/monitor';
    const field = name => document.getElementById('mon-' + name);
    const message = text => { field('message').textContent = text; };
    const denied = 'Biometric consent is required. Review your privacy settings.';
    let session = null;
    let samples = [];
    let visible = false;
    let busy = false;
    let account = 0;
    let identity = null;
    let view = 0;
    let revision = 0;
    let timer;

    // A sign-in change in this tab does not fire a storage event here.
    function sameAccount() {
        if (identity === localStorage.getItem('fluctara_token')) return true;
        forget('Account changed. Reopen Bio Monitor.');
        return false;
    }

    function controls() {
        const linked = visible && Boolean(session);
        field('start-btn').hidden = linked;
        field('stop-btn').hidden = !linked;
        field('session-id').textContent = linked ? session : '--';
        field('sample').hidden = !linked;
        for (const id of ['start-btn', 'stop-btn', 'hr', 'hrv', 'submit']) {
            field(id).disabled = busy;
        }
        field('calculate').disabled = busy || !samples.length;
    }

    function clearLive() {
        field('live').hidden = true;
        field('connection').textContent = '';
        for (const id of ['rate', 'sdnn', 'coherence', 'count']) field(id).textContent = '--';
        field('alerts').replaceChildren();
    }

    function clearReadings() {
        samples = [];
        field('sample').reset();
        field('baseline').textContent = '';
        clearLive();
    }

    function clearStatus() {
        field('status').textContent = '--';
        field('active').textContent = '--';
    }

    // A response from a previous visit must not overwrite this account's display.
    async function loadStatus() {
        const visit = ++view;
        clearStatus();
        try {
            const data = await api.get(root + '/status');
            if (visit !== view || !sameAccount()) return;
            if (data.service !== 'continuous_monitor' ||
                !Number.isSafeInteger(data.active_sessions) || data.active_sessions < 0) {
                throw new Error('Invalid monitor status');
            }
            field('status').textContent = 'Available';
            field('active').textContent = String(data.active_sessions);
        } catch {
            if (visit === view) field('status').textContent = 'Unavailable';
        }
    }

    function cancelPoll() {
        clearTimeout(timer);
        revision++;
    }

    function forget(reason) {
        account++;
        identity = localStorage.getItem('fluctara_token');
        view++;
        cancelPoll();
        session = null;
        busy = false;
        clearStatus();
        clearReadings();
        controls();
        message(reason);
    }

    function finish(reason) {
        cancelPoll();
        session = null;
        clearReadings();
        controls();
        if (visible) {
            message(reason);
            loadStatus();
        }
    }

    function display(data) {
        const info = data.session;
        if (info.session_id !== session) throw new Error('Wrong session');
        if (info.state === 'completed') return finish('Monitor stopped.');
        const metrics = data.current_metrics;
        field('count').textContent = info.sample_count;
        field('rate').textContent = metrics.heart_rate ?? '--';
        field('sdnn').textContent = metrics.hrv_sdnn ?? '--';
        field('coherence').textContent = metrics.coherence ?? '--';
        field('alerts').replaceChildren(...data.recent_alerts.map(alert => {
            const item = document.createElement('li');
            item.textContent = alert.message;
            return item;
        }));
        field('live').hidden = false;
    }

    function refused(error) {
        if (error.message.startsWith('403:')) {
            forget(denied);
            return true;
        }
        if (session && error.message.startsWith('404:')) {
            finish('Session no longer available.');
            return true;
        }
        return false;
    }

    async function poll() {
        if (!visible || busy || !session || !sameAccount()) return;
        const current = ++revision;
        try {
            const data = await api.get(root + '/session/' + session + '/state');
            if (current !== revision || !sameAccount()) return;
            display(data);
            field('connection').textContent = '';
        } catch (error) {
            if (current !== revision || refused(error)) return;
            clearLive();
            field('connection').textContent = 'Readings unavailable. Retrying…';
        }
        if (current === revision) timer = setTimeout(poll, 2000);
    }

    // Serialise writes. Only the server-confirmed stop releases the local handle.
    async function write(path, body, confirm, failure) {
        if (!visible || busy || !sameAccount()) return;
        const owner = account;
        const visit = view;
        cancelPoll();
        busy = true;
        controls();
        message('');
        try {
            const result = await api.post(root + path, body);
            if (owner === account && sameAccount()) confirm(result, visible && visit === view);
        } catch (error) {
            if (owner === account && !refused(error) && visible) message(failure);
        } finally {
            if (owner === account) {
                busy = false;
                controls();
                poll();
            }
        }
    }

    field('start-btn').onclick = () => {
        if (session) return;
        write('/session/start', { sources: ['manual'] }, data => {
            if (!data.session_id) throw new Error('Missing session');
            session = data.session_id;
            if (visible) loadStatus();
        }, 'Start not confirmed. Check the active count before trying again.');
    };

    field('stop-btn').onclick = () => {
        if (!session) return;
        write('/session/' + session + '/stop', undefined, data => {
            if (data.session_id !== session || data.state !== 'completed') {
                throw new Error('Stop not confirmed');
            }
            finish('Monitor stopped.');
        }, 'Stop not confirmed. Try Stop again.');
    };

    field('sample').onsubmit = event => {
        event.preventDefault();
        if (!session || !field('sample').reportValidity()) return;
        const reading = {
            heart_rate: field('hr').valueAsNumber,
            hrv_sdnn: field('hrv').valueAsNumber
        };
        write('/session/' + session + '/sample', { source: 'manual', ...reading }, (data, here) => {
            if (!here || !data.sample_added) return;
            samples.push(reading);
            if (samples.length > 10000) samples.shift();
            field('sample').reset();
            message('Sample recorded.');
        }, 'Sample not confirmed. Check the sample count before resubmitting.');
    };

    field('calculate').onclick = () => {
        if (!session || !samples.length) return;
        write('/baseline/calculate', { samples }, (data, here) => {
            if (!here) return;
            field('baseline').textContent = 'Saved baseline: ' + data.avg_heart_rate +
                ' bpm, SDNN ' + data.avg_hrv_sdnn + ' ms (' + data.sample_count + ' samples).';
        }, 'Baseline not confirmed. Check your connection.');
    };

    window.monitorPanel = {
        activate() {
            if (!session && !busy) identity = localStorage.getItem('fluctara_token');
            sameAccount();
            visible = true;
            controls();
            loadStatus();
            poll();
        },
        deactivate() {
            visible = false;
            view++;
            cancelPoll();
            clearReadings();
            clearStatus();
            controls();
            message('');
        }
    };

    window.addEventListener('auth-expired', () => forget('Sign in again.'));
    window.addEventListener('storage', event => {
        if (event.key === 'fluctara_token' || event.key === null) forget('');
    });
    if (typeof BroadcastChannel !== 'undefined') {
        const channel = new BroadcastChannel('fluctara:privacy-withdrawal');
        channel.onmessage = event => {
            if (event.data === 'PUR-BIOMETRIC') forget('Biometric consent withdrawn.');
        };
    }
})();
