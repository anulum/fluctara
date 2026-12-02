# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stateful TMR gate enforcement, cooldown, locking, and erasure tests

"""Verify stateful TMR gate vetoes, registry eviction, cooldowns, and biometric erasure."""

from __future__ import annotations

from datetime import UTC
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import Response

from fluctara.sleep.tmr import (
    SLEEP_AUDIO_RENDER_PATH,
)
from tests.integration._sleep_audio_helpers import (
    _grant_biometric_choice,
    _sleep_client,
)


def test_stateful_gate_veto_binds_and_halts_overnight_gated_tmr_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Overnight gated_sleep cue rendering consumes stateful gate decisions and halts on veto."""
    from fluctara.api.v1.sleep import get_tmr_gate_registry

    get_tmr_gate_registry().clear()
    holder = {"user_id": "sleeper-gate"}
    client, _factory, engine = _sleep_client(tmp_path, monkeypatch, user_holder=holder)
    try:
        _grant_biometric_choice("sleeper-gate", granted=True)
        plan_resp = client.post(
            "/api/v1/sleep/tmr/plans",
            json={"cue_id": "warm_fifth_g3", "learning_label": "Stateful N3 recall"},
        )
        assert plan_resp.status_code == 200
        plan_id = plan_resp.json()["plan_id"]

        # 1. Overnight gated_sleep without prior gate evaluation fails closed with 409!
        r_unprimed = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "tmr_cue",
                "plan_id": plan_id,
                "cue_context": "gated_sleep",
                "sample_rate": 8000,
            },
        )
        assert r_unprimed.status_code == 409
        assert r_unprimed.json()["detail"]["veto_reason"] == "gate_evaluation_required"

        # 2. Sequential slow-wave delta chunks accumulate statefully across requests!
        fs = 256.0
        n_half = int(fs * 35.0)
        t_half = np.arange(n_half, dtype=np.float64) / fs
        delta_chunk = (55.0 * np.sin(2.0 * np.pi * 1.0 * t_half)).tolist()

        g1 = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": delta_chunk, "sample_rate_hz": fs},
        )
        assert g1.status_code == 200
        assert g1.json()["admitted"] is False
        assert g1.json()["gate_seq"] == 1

        # Second 35s chunk accumulates past server-enforced 60s hysteresis -> ADMITTED statefully!
        g2 = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": delta_chunk, "sample_rate_hz": fs},
        )
        assert g2.status_code == 200
        assert g2.json()["admitted"] is True
        assert g2.json()["gate_seq"] == 2

        # 3. Now overnight gated_sleep cue delivery succeeds and renders plan-bound WAV!
        r_ok = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "tmr_cue",
                "plan_id": plan_id,
                "cue_context": "gated_sleep",
                "sample_rate": 8000,
            },
        )
        assert r_ok.status_code == 200
        assert r_ok.content[:4] == b"RIFF" and r_ok.content[8:12] == b"WAVE"
        assert "tmr_warm_fifth_g3.wav" in r_ok.headers["content-disposition"]

        # 4. Alpha arousal spike latches cooldown veto -> overnight render HALTS with 409!
        n_alpha = int(fs * 2.0)
        t_alpha = np.arange(n_alpha, dtype=np.float64) / fs
        alpha_spike = (50.0 * np.sin(2.0 * np.pi * 10.0 * t_alpha)).tolist()
        g3 = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": alpha_spike, "sample_rate_hz": fs},
        )
        assert g3.status_code == 200
        assert g3.json()["admitted"] is False
        assert g3.json()["veto_reason"] == "alpha_micro_arousal"

        r_halted = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "tmr_cue",
                "plan_id": plan_id,
                "cue_context": "gated_sleep",
                "sample_rate": 8000,
            },
        )
        assert r_halted.status_code == 409
        assert r_halted.json()["detail"]["vetoed"] is True
        assert r_halted.json()["detail"]["veto_reason"] == "alpha_micro_arousal"

        # 5. Even a follow-up 10s delta chunk stays vetoed during stateful 30s arousal cooldown!
        short_delta = delta_chunk[: int(fs * 10.0)]
        g4 = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": short_delta, "sample_rate_hz": fs},
        )
        assert g4.status_code == 200
        assert g4.json()["admitted"] is False
        assert g4.json()["gate_snapshot"]["cooldown_remaining_s"] > 0.0
    finally:
        engine.dispose()


def test_gate_registry_eviction_stale_and_route_plan_mismatch_edges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover gate LRU eviction, stale expiry, plan mismatches, and quota edges."""
    from starlette.requests import Request
    from starlette.responses import Response

    from fluctara.billing.listening_store import ListeningStore
    from fluctara.middleware.quota_manager import (
        QuotaManagerMiddleware,
        _meter_admitted_sleep_chunk,
        _validated_sleep_slice_seconds,
    )
    from fluctara.sleep.sleep_gate import SleepCueGateConfig
    from fluctara.sleep.tmr import TmrGateSessionRegistry, TmrSafetyBounds

    # 1. Registry LRU eviction (max_sessions=1) + stale admission check.
    reg = TmrGateSessionRegistry(max_sessions=1)
    delta = (55.0 * np.sin(2.0 * np.pi * 1.0 * np.arange(256 * 12) / 256.0)).tolist()
    cfg = SleepCueGateConfig(min_sustained_n2_n3_seconds=2.0)
    bounds = TmrSafetyBounds()
    dec1, seq1 = reg.evaluate("u1", "p1", delta, None, bounds=bounds, config=cfg)
    assert dec1.admitted is True and seq1 == 1
    admitted_stale, reason_stale, snap_stale = reg.check_overnight_admission(
        "u1", "p1", max_age_seconds=-1.0
    )
    assert (
        admitted_stale is False
        and reason_stale == "gate_evaluation_stale"
        and snap_stale is not None
    )
    # Inserting a second session evicts the oldest entry (p1).
    reg.evaluate("u1", "p2", delta, None, bounds=bounds, config=cfg)
    admitted_evicted, reason_evicted, _ = reg.check_overnight_admission("u1", "p1")
    assert admitted_evicted is False and reason_evicted == "gate_evaluation_required"
    reg._sessions[("u1", "p2")].last_decision = None
    admitted_none, reason_none, _ = reg.check_overnight_admission("u1", "p2")
    assert admitted_none is False and reason_none == "gate_evaluation_required"

    # 2. ListeningStore read-only validation edge & quota slice-header guard.
    store = ListeningStore(str(tmp_path / "listening_edges.db"))
    try:
        assert store.has_active_listening_admission("", "u1") is False
        assert store.has_active_listening_admission("adm-1", "") is False
    finally:
        store.close()

    dummy_req = Request(
        {"type": "http", "method": "POST", "path": SLEEP_AUDIO_RENDER_PATH, "headers": []}
    )
    assert _validated_sleep_slice_seconds(dummy_req, Response(status_code=200)) is None
    assert (
        _validated_sleep_slice_seconds(
            dummy_req,
            Response(status_code=200, headers={"X-Fluctara-Sleep-Slice-Seconds": "not-a-float"}),
        )
        is None
    )
    assert (
        _validated_sleep_slice_seconds(
            dummy_req, Response(status_code=200, headers={"X-Fluctara-Sleep-Slice-Seconds": "0"})
        )
        is None
    )
    assert _meter_admitted_sleep_chunk(dummy_req, "u1", "adm-1", 4.0) is False

    # 3. Route plan-not-found and mode-mismatch fail-closed errors on gated_sleep & open_loop_sleep.
    holder = {"user_id": "sleeper-edges"}
    client, _factory, engine = _sleep_client(tmp_path, monkeypatch, user_holder=holder)
    try:
        _grant_biometric_choice("sleeper-edges", granted=True)
        gated_plan = client.post(
            "/api/v1/sleep/tmr/plans",
            json={"cue_id": "soft_chime_c4", "learning_label": "Gated only", "mode": "gated_eeg"},
        ).json()["plan_id"]
        open_plan = client.post(
            "/api/v1/sleep/tmr/plans",
            json={
                "cue_id": "warm_fifth_g3",
                "learning_label": "Open only",
                "mode": "open_loop",
                "open_loop_opt_in": True,
                "open_loop_warning_acknowledged": True,
            },
        ).json()["plan_id"]

        assert (
            client.post(
                SLEEP_AUDIO_RENDER_PATH,
                json={"session_type": "tmr_cue", "plan_id": "0" * 32, "cue_context": "gated_sleep"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                SLEEP_AUDIO_RENDER_PATH,
                json={
                    "session_type": "tmr_cue",
                    "plan_id": open_plan,
                    "cue_context": "gated_sleep",
                },
            ).status_code
            == 409
        )
        assert (
            client.post(
                SLEEP_AUDIO_RENDER_PATH,
                json={
                    "session_type": "tmr_cue",
                    "plan_id": "0" * 32,
                    "cue_context": "open_loop_sleep",
                    "open_loop_opt_in": True,
                    "open_loop_warning_acknowledged": True,
                },
            ).status_code
            == 404
        )
        assert (
            client.post(
                SLEEP_AUDIO_RENDER_PATH,
                json={
                    "session_type": "tmr_cue",
                    "plan_id": gated_plan,
                    "cue_context": "open_loop_sleep",
                    "open_loop_opt_in": True,
                    "open_loop_warning_acknowledged": True,
                },
            ).status_code
            == 403
        )
    finally:
        engine.dispose()

    # 4. Middleware pass-through when admission header or slice header is absent.
    import asyncio

    from fastapi import FastAPI

    mini = FastAPI()
    mini.add_middleware(QuotaManagerMiddleware)

    @mini.post(SLEEP_AUDIO_RENDER_PATH)
    async def _no_header() -> Response:
        return Response(content=b"ok", status_code=200)

    @mini.middleware("http")
    async def _auth_state(request: Request, call_next: Any) -> Response:
        request.state.user_id = "u-mw-edge"
        request.state.listening_store = None
        response: Response = await call_next(request)
        return response

    edge_store = ListeningStore(str(tmp_path / "mw_edge.db"))
    try:
        from datetime import datetime

        from fluctara.platform.membership import Tier

        adm = edge_store.admit(
            "u-mw-edge", "intent-edge", "plan:sleep", 120.0, Tier.FREE, datetime.now(UTC)
        )
        mini.state.listening_store = edge_store
        with TestClient(mini) as tc:
            # No header -> falls through to normal quota path
            assert tc.post(SLEEP_AUDIO_RENDER_PATH).status_code == 200
            # Valid header without slice header returns response un-metered
            assert (
                tc.post(
                    SLEEP_AUDIO_RENDER_PATH,
                    headers={"X-Fluctara-Listening-Admission": adm.admission_id},
                ).status_code
                == 200
            )
            assert edge_store.ambient_seconds_used(adm.admission_id, "u-mw-edge") == 0.0
    finally:
        edge_store.close()
        asyncio.get_event_loop_policy()


def test_tmr_gate_enforces_server_policy_non_bypassable_cooldown_and_per_entry_locking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Server rejects caller gate thresholds, refuses reset during cooldown, and locks per entry."""
    import threading

    from fluctara.api.v1.sleep import get_tmr_gate_registry
    from fluctara.sleep import tmr as tmr_mod
    from fluctara.sleep.sleep_gate import SleepCueGateConfig
    from fluctara.sleep.tmr import (
        ArousalCooldownActiveError,
        TmrGateSessionRegistry,
        TmrSafetyBounds,
    )

    for sym in (
        "TmrGateSessionRegistry",
        "MAX_TMR_GATE_SESSIONS",
        "TMR_GATE_ADMISSION_TTL_SECONDS",
        "TMR_GATE_MIN_SUSTAINED_N2_N3_SECONDS",
        "TMR_GATE_AROUSAL_COOLDOWN_SECONDS",
        "ArousalCooldownActiveError",
        "SLEEP_AUDIO_EVIDENCE_CLASS",
    ):
        assert sym in tmr_mod.__all__

    get_tmr_gate_registry().clear()
    holder = {"user_id": "policy-user"}
    client, _factory, engine = _sleep_client(tmp_path, monkeypatch, user_holder=holder)
    try:
        _grant_biometric_choice("policy-user", granted=True)
        plan_id = client.post(
            "/api/v1/sleep/tmr/plans",
            json={"cue_id": "soft_chime_c4", "learning_label": "Policy enforcement"},
        ).json()["plan_id"]

        fs = 256.0
        alpha = (48.0 * np.sin(2.0 * np.pi * 10.0 * np.arange(int(fs * 2.0)) / fs)).tolist()
        short_delta = (55.0 * np.sin(2.0 * np.pi * 1.0 * np.arange(int(fs * 2.0)) / fs)).tolist()

        # 1. Caller cannot supply min_sustained_n2_n3_seconds or arousal_cooldown_seconds (422).
        assert (
            client.post(
                f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
                json={"eeg_uv": short_delta, "min_sustained_n2_n3_seconds": 1.0},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
                json={"eeg_uv": short_delta, "arousal_cooldown_seconds": 1.0},
            ).status_code
            == 422
        )

        # 2. Trigger alpha arousal cooldown, then verify reset_gate=True and sample-rate change
        # both refuse with 409 without shortening or clearing the cooldown.
        veto_r = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": alpha, "sample_rate_hz": fs},
        )
        assert veto_r.status_code == 200
        assert veto_r.json()["gate_snapshot"]["cooldown_remaining_s"] > 0.0

        reset_r = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": short_delta, "sample_rate_hz": fs, "reset_gate": True},
        )
        assert reset_r.status_code == 409

        reconfig_r = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": short_delta, "sample_rate_hz": 128.0},
        )
        assert reconfig_r.status_code == 409

        # 3. Resetting an idle gate (no active cooldown) succeeds cleanly.
        plan2 = client.post(
            "/api/v1/sleep/tmr/plans",
            json={"cue_id": "soft_chime_c4", "learning_label": "Idle reset plan"},
        ).json()["plan_id"]
        assert (
            client.post(
                f"/api/v1/sleep/tmr/plans/{plan2}/evaluate-gate",
                json={"eeg_uv": short_delta, "sample_rate_hz": fs, "reset_gate": True},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/sleep/tmr/plans/{plan2}/evaluate-gate",
                json={"eeg_uv": short_delta, "sample_rate_hz": fs, "reset_gate": True},
            ).status_code
            == 200
        )

        # 4. Per-entry lock: holding owner A's entry lock does not block owner B's evaluation.
        reg = TmrGateSessionRegistry()
        cfg = SleepCueGateConfig(min_sustained_n2_n3_seconds=2.0)
        bounds = TmrSafetyBounds()
        reg.evaluate("owner-a", "p1", short_delta, None, bounds=bounds, config=cfg)
        entry_a = reg._sessions[("owner-a", "p1")]
        b_done = threading.Event()
        with entry_a.lock:

            def _eval_b() -> None:
                reg.evaluate("owner-b", "p1", short_delta, None, bounds=bounds, config=cfg)
                b_done.set()

            worker = threading.Thread(target=_eval_b, daemon=True)
            worker.start()
            assert b_done.wait(timeout=5.0)
            worker.join(timeout=5.0)
        with pytest.raises(ArousalCooldownActiveError):
            reg.evaluate("owner-a", "p1", alpha, None, bounds=bounds, config=cfg)
            reg.evaluate("owner-a", "p1", short_delta, None, bounds=bounds, config=cfg, reset=True)
    finally:
        engine.dispose()


def test_tmr_gate_biometric_forgetter_evicts_on_withdrawal_and_erasure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BIOMETRIC_FORGETTERS evicts all owner TMR gate sessions on withdrawal and erasure."""
    from fluctara.api.v1.sleep import get_tmr_gate_registry
    from fluctara.privacy.biometric_retention import BIOMETRIC_FORGETTERS, forget_biometric_data

    assert "fluctara.api.v1.sleep:forget_tmr_gate_sessions" in BIOMETRIC_FORGETTERS

    get_tmr_gate_registry().clear()
    holder = {"user_id": "alice-bio"}
    client, factory, engine = _sleep_client(tmp_path, monkeypatch, user_holder=holder)
    try:
        _grant_biometric_choice("alice-bio", granted=True)
        _grant_biometric_choice("bob-bio", granted=True)

        alice_plan = client.post(
            "/api/v1/sleep/tmr/plans",
            json={"cue_id": "warm_fifth_g3", "learning_label": "Alice gated plan"},
        ).json()["plan_id"]
        holder["user_id"] = "bob-bio"
        bob_plan = client.post(
            "/api/v1/sleep/tmr/plans",
            json={"cue_id": "warm_fifth_g3", "learning_label": "Bob gated plan"},
        ).json()["plan_id"]

        fs = 256.0
        sustained = (55.0 * np.sin(2.0 * np.pi * 1.0 * np.arange(int(fs * 65.0)) / fs)).tolist()

        holder["user_id"] = "alice-bio"
        assert (
            client.post(
                f"/api/v1/sleep/tmr/plans/{alice_plan}/evaluate-gate",
                json={"eeg_uv": sustained, "sample_rate_hz": fs},
            ).json()["admitted"]
            is True
        )
        holder["user_id"] = "bob-bio"
        assert (
            client.post(
                f"/api/v1/sleep/tmr/plans/{bob_plan}/evaluate-gate",
                json={"eeg_uv": sustained, "sample_rate_hz": fs},
            ).json()["admitted"]
            is True
        )

        # Run forget_biometric_data for alice-bio -> evicts alice's gate, preserves bob's.
        with factory() as db:
            counts = forget_biometric_data("alice-bio", db)
        assert counts["fluctara.api.v1.sleep:forget_tmr_gate_sessions"] == 1

        holder["user_id"] = "alice-bio"
        r_alice = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "tmr_cue",
                "plan_id": alice_plan,
                "cue_context": "gated_sleep",
                "sample_rate": 8000,
            },
        )
        assert r_alice.status_code == 409
        assert r_alice.json()["detail"]["veto_reason"] == "gate_evaluation_required"

        holder["user_id"] = "bob-bio"
        r_bob = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "tmr_cue",
                "plan_id": bob_plan,
                "cue_context": "gated_sleep",
                "sample_rate": 8000,
            },
        )
        assert r_bob.status_code == 200
    finally:
        get_tmr_gate_registry().clear()
        engine.dispose()
