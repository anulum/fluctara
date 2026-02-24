"""Fluctara FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI

from fluctara import __version__


def create_app() -> FastAPI:
    app = FastAPI(
        title="Fluctara",
        version=__version__,
        description="Consciousness-grade audio entrainment engine",
    )

    @app.get("/health")
    async def health():
        return {"status": "ok", "version": __version__}

    return app
