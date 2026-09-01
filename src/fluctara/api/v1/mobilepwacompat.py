# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile/PWA Compatibility
"""Standalone-compatible Phase 19 mobile/PWA routes."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Body
from fastapi.responses import PlainTextResponse

router = APIRouter(prefix="/api/v3/mobile-pwa", tags=["mobile-pwa"])

_PWA_MANIFEST: dict[str, Any] = {
    "name": "Fluctara — SCPN Audio Engine",
    "short_name": "Fluctara",
    "description": "Rust-first SCPN audio engine with biometric feedback and Python",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#0b0d12",
    "theme_color": "#7c5cff",
    "icons": [
        {"src": "/static/img/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "/static/img/icon-512.png", "sizes": "512x512", "type": "image/png"},
    ],
}

_SERVICE_WORKER = """// Fluctara Service Worker
const CACHE_NAME = 'fluctara-cache-v1';
const urlsToCache = [
    '/',
    '/static/index.html',
    '/static/css/style.css',
    '/static/js/api.js',
    '/static/js/app.js',
];
self.addEventListener('install', (event) => {
    event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(urlsToCache)));
});
self.addEventListener('fetch', (event) => {
    event.respondWith(caches.match(event.request).then((r) => r || fetch(event.request)));
});
"""

_QUICK_PRESETS: list[dict[str, Any]] = [
    {
        "id": "focus_5min",
        "name": "Quick Focus",
        "duration": 300,
        "goal": "focus",
        "description": "5-minute focus boost with beta waves",
    },
    {
        "id": "calm_10min",
        "name": "Quick Calm",
        "duration": 600,
        "goal": "relax",
        "description": "10-minute alpha relaxation",
    },
    {
        "id": "sleep_15min",
        "name": "Sleep Onset",
        "duration": 900,
        "goal": "sleep",
        "description": "15-minute delta sleep induction",
    },
]


@router.get("/manifest.json")
def get_pwa_manifest() -> dict[str, Any]:
    return _PWA_MANIFEST


@router.get("/service-worker.js", response_class=PlainTextResponse)
def get_service_worker() -> PlainTextResponse:
    return PlainTextResponse(_SERVICE_WORKER, media_type="application/javascript")


@router.get("/config")
def get_mobile_config() -> dict[str, Any]:
    return {
        "version": "1.0.0",
        "api_version": "v3",
        "features": {
            "offline_mode": True,
            "push_notifications": True,
            "biometric_auth": False,
            "haptic_feedback": True,
        },
    }


@router.get("/health")
def mobile_health_check() -> dict[str, Any]:
    return {
        "status": "healthy",
        "timestamp": time.time(),
        "server_time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


@router.post("/register-device")
def register_mobile_device(
    device_id: str = Body(...),
    platform: str = Body(...),
    push_token: str | None = Body(None),
) -> dict[str, Any]:
    return {
        "success": True,
        "device_id": device_id,
        "platform": platform,
        "push_token_registered": push_token is not None,
    }


@router.get("/quick-session")
def get_quick_session_options() -> dict[str, Any]:
    return {"presets": _QUICK_PRESETS}
