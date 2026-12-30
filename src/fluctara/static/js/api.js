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

async function request(method, path, body) {
    const opts = { method, headers: authHeaders() };
    if (body !== undefined) opts.body = JSON.stringify(body);
    const res = await fetch(`${API_BASE}${path}`, opts);
    // Ignore a late refusal from the previous sign-in.
    if (res.status === 401 && opts.headers.Authorization === authHeaders().Authorization) {
        localStorage.removeItem('fluctara_token');
        window.dispatchEvent(new CustomEvent('auth-expired'));
    }
    if (!res.ok) {
        const text = await res.text().catch(() => res.statusText);
        const failure = new Error(`${res.status}: ${text}`);
        failure.status = res.status;
        throw failure;
    }
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return res.json();
    return res;
}

async function fetchBinary(method, path, body) {
    const opts = { method, headers: authHeaders() };
    if (body !== undefined) opts.body = JSON.stringify(body);
    const res = await fetch(`${API_BASE}${path}`, opts);
    if (!res.ok) throw new Error(`${res.status}: ${res.statusText}`);
    return res.blob();
}

window.api = {
    get: (path) => request('GET', path),
    post: (path, body) => request('POST', path, body),
    patch: (path, body) => request('PATCH', path, body),
    del: (path) => request('DELETE', path),
    binary: (path, body) => fetchBinary('POST', path, body),
};
