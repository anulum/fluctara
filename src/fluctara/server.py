"""Fluctara FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI

from fluctara import __version__
from fluctara.api.v1.audio import router as audio_router
from fluctara.api.v1.biometrics import router as biometrics_router
from fluctara.api.v1.entrainment import router as entrainment_router
from fluctara.api.v1.evs import router as evs_router
from fluctara.api.v1.scpn import router as scpn_router
from fluctara.api.v1.ssgf import router as ssgf_router
from fluctara.ws.entrainment import router as ws_entrainment_router
from fluctara.ws.evs import router as ws_evs_router
from fluctara.ws.scpn import router as ws_scpn_router
from fluctara.ws.ssgf import router as ws_ssgf_router


def create_app() -> FastAPI:
    app = FastAPI(
        title="Fluctara",
        version=__version__,
        description="Consciousness-grade audio entrainment engine",
    )

    app.include_router(audio_router)
    app.include_router(biometrics_router)
    app.include_router(entrainment_router)
    app.include_router(evs_router)
    app.include_router(scpn_router)
    app.include_router(ssgf_router)
    app.include_router(ws_evs_router)
    app.include_router(ws_entrainment_router)
    app.include_router(ws_scpn_router)
    app.include_router(ws_ssgf_router)

    @app.get("/health")
    async def health():
        return {"status": "ok", "version": __version__}

    return app
