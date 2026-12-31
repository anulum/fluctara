# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep audio 8-hour lease and WAV duration metering tests

"""Verify 8-hour sleep listening leases, exact WAV slice metering, and clipped tails."""

from __future__ import annotations

import io
import wave
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from fluctara.api.v1.deps import get_current_user_id
from fluctara.billing.listening_store import ListeningStore
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.middleware.quota_manager import (
    LISTENING_ADMISSION_HEADER,
    QuotaManagerMiddleware,
)
from fluctara.platform.membership import Tier
from fluctara.sleep.orm_store import ORMSleepStore
from fluctara.sleep.tmr import (
    SLEEP_AUDIO_RENDER_PATH,
)
from tests.asgi_call_support import answer, handler_app
from tests.integration._sleep_audio_helpers import (
    _grant_biometric_choice,
)


@pytest.mark.anyio
async def test_eight_hour_sleep_audio_lease_meters_14400_slices_without_429() -> None:
    """14,400 sleep-audio slices under an 8-hour listening admission never hit daily HTTP quota."""
    store = ListeningStore(":memory:")
    try:
        now = datetime(2026, 11, 27, 2, 0, tzinfo=UTC)
        admission = store.admit(
            "sleeper-8h",
            "intent-sleep-audio-8h",
            "plan:sleep-induction-8h",
            28_800.0,
            Tier.ENTERPRISE,
            now,
        )
        assert store.start(admission.admission_id, "sleeper-8h") is True

        # Reject invalid chunk durations on both ambient and generic listening meters.
        assert not store.meter_ambient_chunk(admission.admission_id, "sleeper-8h", 9.0)
        assert not store.meter_listening_chunk(admission.admission_id, "sleeper-8h", 0.0)
        assert not store.meter_listening_chunk(admission.admission_id, "sleeper-8h", 61.0)
        assert not store.meter_listening_chunk("", "sleeper-8h", 2.0)

        fake_app = FastAPI()
        fake_app.state.listening_store = store

        async def ok_next(req: Request) -> Response:
            """Return a 200 OK response carrying validated slice seconds metadata."""
            req.state.sleep_rendered_seconds = 2.0
            return PlainTextResponse(
                "sleep-slice-ok",
                status_code=200,
                headers={"X-Fluctara-Sleep-Slice-Seconds": "2.000"},
            )

        middleware = QuotaManagerMiddleware(handler_app(ok_next), default_tier="premium")

        def make_sleep_req(uid: str, admission_header: str | None) -> Request:
            """Construct an authenticated POST request targeting SLEEP_AUDIO_RENDER_PATH."""
            raw_headers: list[tuple[bytes, bytes]] = []
            if admission_header is not None:
                raw_headers.append(
                    (
                        LISTENING_ADMISSION_HEADER.lower().encode("latin-1"),
                        admission_header.encode("latin-1"),
                    )
                )
            req = Request(
                {
                    "type": "http",
                    "method": "POST",
                    "path": SLEEP_AUDIO_RENDER_PATH,
                    "headers": raw_headers,
                    "client": ("127.0.0.1", 51000),
                    "app": fake_app,
                }
            )
            req.state.user_id = uid
            req.state.tier = "premium"
            return req

        # 14,400 slices (8 hours @ 2 s) exceeds the 10,000 daily HTTP cap cleanly!
        for _ in range(14_400):
            res = await answer(
                middleware,
                make_sleep_req("sleeper-8h", admission.admission_id),
            )
            assert res.status_code == 200
        assert store.ambient_seconds_used(admission.admission_id, "sleeper-8h") == 28_800.0

        # Foreign caller or missing header cannot bypass daily quota.
        foreign = await answer(
            middleware,
            make_sleep_req("other-user", admission.admission_id),
        )
        assert foreign.status_code == 200
        assert middleware._counters["other-user"]["_total"] == 1

        # Broken listening store degrades cleanly to normal daily quota rather than crashing.
        broken_app = FastAPI()
        broken_app.state.listening_store = object()
        broken_req = Request(
            {
                "type": "http",
                "method": "POST",
                "path": SLEEP_AUDIO_RENDER_PATH,
                "headers": [
                    (
                        LISTENING_ADMISSION_HEADER.lower().encode("latin-1"),
                        admission.admission_id.encode("latin-1"),
                    )
                ],
                "client": ("127.0.0.1", 51001),
                "app": broken_app,
            }
        )
        broken_req.state.user_id = "fallback-user"
        broken_req.state.tier = "premium"
        res_broken = await answer(middleware, broken_req)
        assert res_broken.status_code == 200
        assert middleware._counters["fallback-user"]["_total"] == 1
    finally:
        store.close()


def test_real_wav_slice_metering_accounts_exact_duration_clipped_tail_and_zero_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QuotaManagerMiddleware meters actual rendered WAV seconds only on 2xx responses."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from fluctara.api.v1.deps import get_current_user_id
    from fluctara.api.v1.sleep import _engine, get_tmr_gate_registry
    from fluctara.api.v1.sleep import router as sleep_router
    from fluctara.db.models import Base

    get_tmr_gate_registry().clear()
    db_file = tmp_path / "sleep_meter_e2e.db"
    lstore = ListeningStore(str(tmp_path / "listening_meter_e2e.db"))
    engine = create_engine(
        sqlite_url_for_path(db_file),
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    db_session = factory()
    orm_store = ORMSleepStore(db_session)

    app = FastAPI()
    app.state.listening_store = lstore

    app.add_middleware(QuotaManagerMiddleware, default_tier="premium")

    @app.middleware("http")
    async def attach_auth(request: Request, call_next: Any) -> Response:
        request.state.user_id = "meter-user"
        request.state.tier = "premium"
        resp: Response = await call_next(request)
        return resp

    app.include_router(sleep_router)
    app.dependency_overrides[get_current_user_id] = lambda: "meter-user"
    app.dependency_overrides[_engine] = lambda: orm_store

    try:
        now = datetime(2026, 11, 28, 1, 0, tzinfo=UTC)
        # Short 10-second listening admission (+ 64s prefetch slack -> 74s total ceiling)
        adm = lstore.admit(
            "meter-user", "intent-real-wav", "plan:sleep-real", 10.0, Tier.PREMIUM, now
        )
        assert lstore.start(adm.admission_id, "meter-user") is True
        hdr = {LISTENING_ADMISSION_HEADER: adm.admission_id}

        with TestClient(app) as client:
            # 1. Actual 4.0s WAV slice meters EXACTLY 4.0s (not hardcoded 2.0s!).
            r1 = client.post(
                SLEEP_AUDIO_RENDER_PATH,
                headers=hdr,
                json={
                    "session_type": "sleep_induction",
                    "duration_seconds": 10.0,
                    "offset_seconds": 0.0,
                    "chunk_seconds": 4.0,
                    "sample_rate": 8000,
                },
            )
            assert r1.status_code == 200
            assert r1.headers["x-fluctara-sleep-slice-seconds"] == "4.000000"
            assert r1.content[:4] == b"RIFF" and r1.content[8:12] == b"WAVE"
            assert lstore.ambient_seconds_used(adm.admission_id, "meter-user") == pytest.approx(4.0)

            # 2. Final clipped slice (offset=8.5, duration=10.0, chunk=4.0 -> 1.5s actual WAV)
            r2 = client.post(
                SLEEP_AUDIO_RENDER_PATH,
                headers=hdr,
                json={
                    "session_type": "sleep_induction",
                    "duration_seconds": 10.0,
                    "offset_seconds": 8.5,
                    "chunk_seconds": 4.0,
                    "sample_rate": 8000,
                },
            )
            assert r2.status_code == 200
            assert r2.headers["x-fluctara-sleep-slice-seconds"] == "1.500000"
            assert lstore.ambient_seconds_used(adm.admission_id, "meter-user") == pytest.approx(5.5)

            # 3. Failed 422 render meters ZERO seconds against the SQLite ledger!
            r_bad = client.post(
                SLEEP_AUDIO_RENDER_PATH,
                headers=hdr,
                json={
                    "session_type": "sleep_induction",
                    "duration_seconds": 10.0,
                    "offset_seconds": 12.0,
                    "chunk_seconds": 4.0,
                },
            )
            assert r_bad.status_code == 422
            assert lstore.ambient_seconds_used(adm.admission_id, "meter-user") == pytest.approx(5.5)

            # 4. Failed 409 vetoed gated_sleep render also meters ZERO seconds!
            _grant_biometric_choice("meter-user", granted=True)
            plan_id = client.post(
                "/api/v1/sleep/tmr/plans",
                json={"cue_id": "soft_chime_c4", "learning_label": "Meter veto check"},
            ).json()["plan_id"]
            r_veto = client.post(
                SLEEP_AUDIO_RENDER_PATH,
                headers=hdr,
                json={
                    "session_type": "tmr_cue",
                    "plan_id": plan_id,
                    "cue_context": "gated_sleep",
                },
            )
            assert r_veto.status_code == 409
            assert lstore.ambient_seconds_used(adm.admission_id, "meter-user") == pytest.approx(5.5)

            # 5. Exhausting remaining listening headroom (5.5+60=65.5 <= 74; +20 -> 429).
            r3 = client.post(
                SLEEP_AUDIO_RENDER_PATH,
                headers=hdr,
                json={
                    "session_type": "sleep_induction",
                    "duration_seconds": 120.0,
                    "offset_seconds": 0.0,
                    "chunk_seconds": 60.0,
                    "sample_rate": 8000,
                },
            )
            assert r3.status_code == 200
            assert lstore.ambient_seconds_used(adm.admission_id, "meter-user") == pytest.approx(
                65.5
            )
            r_over = client.post(
                SLEEP_AUDIO_RENDER_PATH,
                headers=hdr,
                json={
                    "session_type": "sleep_induction",
                    "duration_seconds": 120.0,
                    "offset_seconds": 60.0,
                    "chunk_seconds": 20.0,
                    "sample_rate": 8000,
                },
            )
            assert r_over.status_code == 429
            assert lstore.ambient_seconds_used(adm.admission_id, "meter-user") == pytest.approx(
                65.5
            )
    finally:
        db_session.close()
        lstore.close()
        engine.dispose()


def test_sub_millisecond_clipped_tail_matches_wav_header_and_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 1-frame clipped tail reports exact WAV duration in headers and meters the same amount."""
    from fluctara.platform.auth import create_token
    from fluctara.server import _AUTH_SECRET, create_app

    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "sleep_tail.db"),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    listening_db = tmp_path / "listening_tail.db"
    store = ListeningStore(str(listening_db))
    app = create_app()
    app.state.listening_store = store

    def _override_db() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user_id] = lambda: "tail-user"

    try:
        admission = store.admit(
            "tail-user",
            "intent-tail",
            "plan:core-sleep-tail",
            60.0,
            Tier.ENTERPRISE,
            datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        )
        assert store.start(admission.admission_id, "tail-user") is True
        token = create_token("tail-user", _AUTH_SECRET)
        client = TestClient(app)
        resp = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            headers={
                "Authorization": f"Bearer {token}",
                LISTENING_ADMISSION_HEADER: admission.admission_id,
            },
            json={
                "session_type": "core_sleep",
                "duration_seconds": 10.0,
                "offset_seconds": 9.9998,
                "chunk_seconds": 8.0,
                "sample_rate": 8000,
            },
        )
        assert resp.status_code == 200, resp.text
        with wave.open(io.BytesIO(resp.content), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
        assert frames == 1
        assert rate == 8000
        expected_seconds = frames / float(rate)
        header_val = resp.headers["x-fluctara-sleep-slice-seconds"]
        assert header_val == f"{expected_seconds:.6f}"
        assert float(header_val) == pytest.approx(expected_seconds, abs=1e-9)
        assert float(header_val) > 0.0
        row = store._connection.execute(
            "SELECT ambient_seconds_used FROM listening_admissions WHERE admission_id=?",
            (admission.admission_id,),
        ).fetchone()
        assert row is not None
        assert float(row[0]) == pytest.approx(expected_seconds, abs=1e-9)
    finally:
        store.close()
        engine.dispose()
