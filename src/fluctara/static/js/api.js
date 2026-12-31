// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Account requests for the built-in panels

const API_BASE = window.location.origin;

function authHeaders() {
    const token = localStorage.getItem('fluctara_token');
    const h = { 'Content-Type': 'application/json' };
    if (token) h['Authorization'] = `Bearer ${token}`;
    return h;
}

async function request(method, path, body, { intent, signal } = {}) {
    const opts = { method, headers: authHeaders(), signal };
    if (intent) opts.headers['Idempotency-Key'] = intent;
    if (body !== undefined) opts.body = JSON.stringify(body);
    const res = await fetch(`${API_BASE}${path}`, opts);
    // Ignore a late refusal from the previous sign-in.
    if (res.status === 401 && opts.headers.Authorization === authHeaders().Authorization) {
        localStorage.removeItem('fluctara_token');
        window.dispatchEvent(new CustomEvent('auth-expired'));
    }
    if (!res.ok) {
        const explanations = {
            401: 'Sign in again to continue.',
            402: 'This feature requires a different membership.',
            403: 'This account does not have access to the requested action.',
            422: 'Check the values and try again.',
            503: 'This service is unavailable. Please try again later.',
        };
        const detail = await res.json().then(body => body.detail).catch(() => null);
        const reason = typeof detail === 'string'
            ? detail
            : detail?.message || explanations[res.status] || res.statusText;
        const failure = new Error(`${res.status}: ${reason}`);
        failure.status = res.status;
        failure.code = detail?.code;
        failure.released = res.headers.get('X-Fluctara-Operation-State') === 'released';
        throw failure;
    }
    if (intent) return res;
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return res.json();
    return res;
}

/**
 * Keep one unfinished request per generator for the lifetime of this dashboard.
 * A retry with the same parameters can recover a lost response. A completed
 * download or a change of parameters starts a fresh operation on the next click.
 */
const pendingAudio = new Map();

/** Follow the original operation. An admission receipt is never a WAV file. */
async function fetchAudio(path, body) {
    const params = JSON.stringify(body);
    let intent = pendingAudio.get(path);
    if (intent?.params !== params) {
        intent = { params, key: crypto.randomUUID() };
        pendingAudio.set(path, intent);
    }
    const release = () => {
        if (pendingAudio.get(path) === intent) pendingAudio.delete(path);
    };
    const account = authHeaders().Authorization;
    const signal = AbortSignal.timeout(120_000);
    const current = () => {
        if (account !== authHeaders().Authorization) throw new Error('Account changed. Generate again.');
    };
    try {
        let response = await request('POST', path, body, { intent: intent.key, signal });
        current();
        if (response.status === 202) {
            const receipt = await response.json();
            const route = `/api/v1/audio/operations/${encodeURIComponent(receipt.operation_id)}`;
            let state = receipt.state;
            while (state !== 'completed') {
                current();
                const progress = await request('GET', route + '?wait=15', undefined, { signal });
                state = progress.state;
                if (state === 'released') {
                    release();
                    throw new Error('Generation ended without a file. Try again.');
                }
            }
            current();
            response = await request('GET', route + '/result', undefined, { signal });
        }
        const file = await response.blob();
        current();
        if (file.type !== 'audio/wav' || !file.size) throw new Error('The response was not a WAV file.');
        release();
        return file;
    } catch (error) {
        if (error.released) release();
        throw error;
    }
}

window.api = {
    get: (path) => request('GET', path),
    post: (path, body) => request('POST', path, body),
    patch: (path, body) => request('PATCH', path, body),
    del: (path) => request('DELETE', path),
    binary: fetchAudio,
};
