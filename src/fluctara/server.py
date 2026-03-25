"""Fluctara FastAPI application factory."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from fluctara import __version__
from fluctara.api.v1.advancedai import router as advancedai_router
from fluctara.api.v1.analytics import router as analytics_router
from fluctara.api.v1.audio import router as audio_router
from fluctara.api.v1.auth import router as auth_router
from fluctara.api.v1.biometrics import router as biometrics_router
from fluctara.api.v1.cgp import (
    cgm_router,
    cgp_router,
    coach_router,
    edu_router,
    group_router,
    kb_router,
    sw_alerts_router,
)
from fluctara.api.v1.clinical import router as clinical_router
from fluctara.api.v1.clinicalcert import router as clinicalcert_router
from fluctara.api.v1.clinicalvalidation import router as clinicalvalidation_router
from fluctara.api.v1.closedloop import router as closedloop_router
from fluctara.api.v1.collab import router as collab_router
from fluctara.api.v1.community import router as community_router
from fluctara.api.v1.content import router as content_router
from fluctara.api.v1.cosmic import router as cosmic_router
from fluctara.api.v1.crossmodal import router as crossmodal_router
from fluctara.api.v1.cymatics import router as cymatics_router
from fluctara.api.v1.datacollection import router as datacollection_router
from fluctara.api.v1.devices import router as devices_router
from fluctara.api.v1.enterprise import router as enterprise_router
from fluctara.api.v1.entrainment import router as entrainment_router
from fluctara.api.v1.evs import router as evs_router
from fluctara.api.v1.expansion import router as expansion_router
from fluctara.api.v1.federated import router as federated_router
from fluctara.api.v1.fnirs import router as fnirs_router
from fluctara.api.v1.gamification import router as gamification_router
from fluctara.api.v1.globalexp import router as globalexp_router
from fluctara.api.v1.hardwarev2 import router as hardwarev2_router
from fluctara.api.v1.hub import router as hub_router
from fluctara.api.v1.i18n import router as i18n_router
from fluctara.api.v1.immersive import router as immersive_router
from fluctara.api.v1.intelligence import router as intelligence_router
from fluctara.api.v1.marketplace import router as marketplace_router
from fluctara.api.v1.membership import router as membership_router
from fluctara.api.v1.mobile import router as mobile_router
from fluctara.api.v1.multitenant import router as multitenant_router
from fluctara.api.v1.notifications import router as notifications_router
from fluctara.api.v1.onboarding import router as onboarding_router
from fluctara.api.v1.orchestrator import router as orchestrator_router
from fluctara.api.v1.personalization import router as personalization_router
from fluctara.api.v1.predictive import router as predictive_router
from fluctara.api.v1.presets import router as presets_router
from fluctara.api.v1.privacy import router as privacy_router
from fluctara.api.v1.profileio import router as profileio_router
from fluctara.api.v1.protocolgen import router as protocolgen_router
from fluctara.api.v1.protocols import router as protocols_router
from fluctara.api.v1.reporting import router as reporting_router
from fluctara.api.v1.research import router as research_router
from fluctara.api.v1.researchcollab import router as researchcollab_router
from fluctara.api.v1.scpn import router as scpn_router
from fluctara.api.v1.sdk import router as sdk_router
from fluctara.api.v1.sessions import router as sessions_router
from fluctara.api.v1.sleep import router as sleep_router
from fluctara.api.v1.spaceweather import router as spaceweather_router
from fluctara.api.v1.ssgf import router as ssgf_router
from fluctara.api.v1.sync import router as sync_router
from fluctara.api.v1.temporal import router as temporal_router
from fluctara.api.v1.therapy import router as therapy_router
from fluctara.api.v1.voice import router as voice_router
from fluctara.api.v1.voiceai import router as voiceai_router
from fluctara.api.v1.webxr import router as webxr_router
from fluctara.api.v1.wellnessai import router as wellnessai_router
from fluctara.config import DEFAULT_CORS_ORIGINS
from fluctara.middleware.core import AccessLogMiddleware, RequestIDMiddleware
from fluctara.middleware.input_validator import InputValidatorMiddleware
from fluctara.middleware.rate_limiter import RateLimiterMiddleware
from fluctara.middleware.security_headers import SecurityHeadersMiddleware
from fluctara.ws.closedloop import router as ws_closedloop_router
from fluctara.ws.devices import router as ws_devices_router
from fluctara.ws.entrainment import router as ws_entrainment_router
from fluctara.ws.evs import router as ws_evs_router
from fluctara.ws.orchestrator import router as ws_orchestrator_router
from fluctara.ws.scpn import router as ws_scpn_router
from fluctara.ws.ssgf import router as ws_ssgf_router

_STATIC_DIR = Path(__file__).parent / "static"


def create_app(cors_origins: list[str] | None = None) -> FastAPI:
    app = FastAPI(
        title="Fluctara",
        version=__version__,
        description="Consciousness-grade audio entrainment engine",
    )

    # Middleware stack (outermost first — Starlette processes bottom-to-top)
    app.add_middleware(SecurityHeadersMiddleware, enable_hsts=True)
    app.add_middleware(InputValidatorMiddleware, max_body_bytes=1_048_576)
    app.add_middleware(
        RateLimiterMiddleware,
        requests_per_window=30,
        window_seconds=60,
        path_prefix="/api/v1/audio",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins or DEFAULT_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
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
    app.include_router(protocols_router)
    app.include_router(analytics_router)
    app.include_router(content_router)
    app.include_router(cymatics_router)
    app.include_router(sleep_router)
    app.include_router(immersive_router)
    app.include_router(voiceai_router)
    app.include_router(datacollection_router)
    app.include_router(hub_router)
    app.include_router(multitenant_router)
    app.include_router(expansion_router)
    app.include_router(protocolgen_router)
    app.include_router(reporting_router)
    app.include_router(collab_router)
    app.include_router(predictive_router)
    app.include_router(privacy_router)
    app.include_router(cgp_router)
    app.include_router(sw_alerts_router)
    app.include_router(group_router)
    app.include_router(edu_router)
    app.include_router(kb_router)
    app.include_router(coach_router)
    app.include_router(cgm_router)
    app.include_router(notifications_router)
    app.include_router(marketplace_router)
    app.include_router(federated_router)
    app.include_router(webxr_router)
    app.include_router(research_router)
    app.include_router(sdk_router)
    app.include_router(i18n_router)
    app.include_router(voice_router)
    app.include_router(researchcollab_router)
    app.include_router(globalexp_router)
    app.include_router(advancedai_router)
    app.include_router(community_router)
    app.include_router(clinicalcert_router)
    app.include_router(hardwarev2_router)
    app.include_router(enterprise_router)
    app.include_router(mobile_router)
    app.include_router(therapy_router)
    app.include_router(fnirs_router)
    app.include_router(gamification_router)
    app.include_router(clinicalvalidation_router)
    app.include_router(wellnessai_router)
    app.include_router(orchestrator_router)
    app.include_router(personalization_router)
    app.include_router(ws_orchestrator_router)
    app.include_router(temporal_router)
    app.include_router(cosmic_router)
    app.include_router(spaceweather_router)
    app.include_router(crossmodal_router)
    app.include_router(membership_router)
    app.include_router(sync_router)
    app.include_router(presets_router)
    app.include_router(onboarding_router)
    app.include_router(profileio_router)

    @app.get("/health")
    async def health():
        checks = {"api": "ok", "version": __version__}
        try:
            from fluctara.db.engine import get_engine

            engine = get_engine()
            with engine.connect() as conn:
                conn.execute(__import__("sqlalchemy").text("SELECT 1"))
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "unavailable"
        checks["status"] = "ok" if checks.get("database") == "ok" else "degraded"
        return checks

    if _STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(_STATIC_DIR), html=True), name="static")

        @app.get("/", include_in_schema=False)
        async def root():
            return RedirectResponse("/static/index.html")

    return app
