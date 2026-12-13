// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Offline quick timer
const prefix = 'fluctara-quick-timer-';
const version = prefix + 'v1';
const files = ['index.html', 'icon.svg', 'manifest.webmanifest', 'presets.json', 'timer.js'];
const urls = files.map(file => new URL('/static/mobile/' + file, self.location.origin).href);

self.addEventListener('install', event => {
    event.waitUntil(caches.open(version).then(cache => cache.addAll(urls)));
});

self.addEventListener('activate', event => {
    event.waitUntil((async () => {
        const keys = await caches.keys();
        for (const key of keys) {
            if (key.startsWith(prefix) && key !== version) await caches.delete(key);
        }
        await self.clients.claim();
    })());
});

self.addEventListener('fetch', event => {
    const request = event.request;
    if (request.method !== 'GET' || !urls.includes(request.url)) return;
    event.respondWith((async () => {
        const cache = await caches.open(version);
        return await cache.match(request) || fetch(request);
    })());
});
