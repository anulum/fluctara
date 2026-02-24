"""Fluctara FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from fluctara import __version__
from fluctara.api.v1.audio import router as audio_router
from fluctara.api.v1.auth import router as auth_router
from fluctara.api.v1.biometrics import router as biometrics_router
from fluctara.api.v1.clinical import router as clinical_router
from fluctara.api.v1.closedloop import router as closedloop_router
from fluctara.api.v1.devices import router as devices_router
from fluctara.api.v1.entrainment import router as entrainment_router
from fluctara.api.v1.evs import router as evs_router
from fluctara.api.v1.intelligence import router as intelligence_router
from fluctara.api.v1.scpn import router as scpn_router
from fluctara.api.v1.sessions import router as sessions_router
from fluctara.api.v1.ssgf import router as ssgf_router
from fluctara.config import DEFAULT_CORS_ORIGINS
from fluctara.middleware.core import AccessLogMiddleware, RequestIDMiddleware
from fluctara.ws.closedloop import router as ws_closedloop_router
from fluctara.ws.devices import router as ws_devices_router
from fluctara.ws.entrainment import router as ws_entrainment_router
from fluctara.ws.evs import router as ws_evs_router
from fluctara.ws.scpn import router as ws_scpn_router
from fluctara.ws.ssgf import router as ws_ssgf_router


def create_app(cors_origins: list[str] | None = None) -> FastAPI:
    app = FastAPI(
        title="Fluctara",
        version=__version__,
        description="Consciousness-grade audio entrainment engine",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins or DEFAULT_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIDMiddleware)

    app.include_router(auth_router)
    app.include_router(audio_router)
    app.include_router(clinical_router)
    app.include_router(closedloop_router)
    app.include_router(biometrics_router)
    app.include_router(entrainment_router)
    app.include_router(evs_router)
    app.include_router(intelligence_router)
    app.include_router(scpn_router)
    app.include_router(sessions_router)
    app.include_router(ssgf_router)
    app.include_router(ws_evs_router)
    app.include_router(ws_entrainment_router)
    app.include_router(ws_scpn_router)
    app.include_router(ws_ssgf_router)
    app.include_router(devices_router)
    app.include_router(ws_closedloop_router)
    app.include_router(ws_devices_router)

    @app.get("/health")
    async def health():
        return {"status": "ok", "version": __version__}

    return app
