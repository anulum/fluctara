# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Targeted memory reactivation plan, cue bounds, and persistence tests

"""Verify TMR cue amplitude caps, cosine ramps, arousal veto, sealing, and store conflicts."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy import text as sql_text
from sqlalchemy.orm import sessionmaker

from fluctara.audio.quality import decode_wav
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import SEALED_PAYLOAD_PREFIX
from fluctara.db.models import Base, GenericStore
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.sleep.observations import SleepRecordConflict
from fluctara.sleep.orm_store import ORMSleepStore
from fluctara.sleep.sleep_audio import (
    render_tmr_cue,
)
from fluctara.sleep.tmr import (
    MAX_TMR_RECALL_LOGS,
    SLEEP_AUDIO_RENDER_PATH,
    TMR_EVIDENCE_CLASS,
    TMR_MAX_ABSOLUTE_DBFS,
    TMR_MAX_RELATIVE_DB,
    TMR_MIN_RAMP_MS,
    TMR_OPEN_LOOP_WARNING,
    TmrCueId,
    TmrReplayController,
    TmrSafetyBounds,
    validate_tmr_plan_input,
    validate_tmr_recall_input,
)
from tests.integration._sleep_audio_helpers import (
    _grant_biometric_choice,
    _sleep_client,
)


def test_tmr_cue_amplitude_caps_cosine_ramps_and_open_loop_default_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TMR cues obey <= -12 dB rel, <= -24 dBFS abs, >= 500 ms cosine ramp, and default-OFF."""
    client, _factory, engine = _sleep_client(tmp_path, monkeypatch, user_holder={"user_id": "u1"})
    try:
        # 1. Verify all 4 cues obey relative and absolute peak caps plus cosine ramps.
        for cue_id in TmrCueId:
            resp = client.post(
                SLEEP_AUDIO_RENDER_PATH,
                json={
                    "session_type": "tmr_cue",
                    "cue_id": cue_id.value,
                    "cue_context": "daytime_audition",
                    "sample_rate": 8000,
                    "tmr_bounds": {
                        "bed_dbfs": -10.0,  # -10 + (-12) = -22 dBFS -> capped to -24 dBFS!
                        "relative_db": -12.0,
                        "absolute_dbfs": -24.0,
                        "ramp_ms": 500.0,
                        "duration_ms": 2000.0,
                    },
                },
            )
            assert resp.status_code == 200, resp.text
            assert resp.headers["x-fluctara-sleep-evidence-class"] == TMR_EVIDENCE_CLASS
            assert resp.headers["x-fluctara-sleep-peak-dbfs"] == "-24.00"
            audio, fmt = decode_wav(resp.content)
            assert fmt["sample_rate"] == 8000
            assert audio.shape == (16_000, 2)
            peak = float(np.max(np.abs(audio)))
            cap_abs = 10.0 ** (TMR_MAX_ABSOLUTE_DBFS / 20.0)
            assert peak <= cap_abs + 1e-4
            assert peak >= cap_abs * 0.90
            # Gentle >= 500 ms cosine onset/offset: ends start/stop at 0 and early 50 ms < 5% peak.
            assert abs(float(audio[0, 0])) <= 1e-4
            assert abs(float(audio[-1, 0])) <= 1e-4
            early_peak = float(np.max(np.abs(audio[:400, :])))  # first 50 ms @ 8 kHz
            late_peak = float(np.max(np.abs(audio[-400:, :])))  # final 50 ms @ 8 kHz
            assert early_peak < peak * 0.05
            assert late_peak < peak * 0.05

        # Relative cap binds below -24 dBFS when bed is quiet (-20 + (-12) = -32 dBFS).
        rel_resp = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "tmr_cue",
                "cue_id": "warm_fifth_g3",
                "cue_context": "daytime_audition",
                "sample_rate": 8000,
                "tmr_bounds": {
                    "bed_dbfs": -20.0,
                    "relative_db": -12.0,
                    "absolute_dbfs": -24.0,
                    "ramp_ms": 500.0,
                    "duration_ms": 1500.0,
                },
            },
        )
        assert rel_resp.status_code == 200
        assert rel_resp.headers["x-fluctara-sleep-peak-dbfs"] == "-32.00"
        rel_audio, _ = decode_wav(rel_resp.content)
        assert float(np.max(np.abs(rel_audio))) <= 10.0 ** (-32.0 / 20.0) + 1e-4

        # 2. Uncapped 0 dBFS, > -12 dB relative, or abrupt < 500 ms ramp are REFUSED fail-closed!
        for bad_bounds in (
            {"absolute_dbfs": 0.0},
            {"relative_db": -6.0},
            {"ramp_ms": 10.0},
            {"ramp_ms": 600.0, "duration_ms": 1000.0},
        ):
            bad = client.post(
                SLEEP_AUDIO_RENDER_PATH,
                json={"session_type": "tmr_cue", "tmr_bounds": bad_bounds},
            )
            assert bad.status_code == 422

        # Direct domain validation edge cases.
        for kw in (
            {"bed_dbfs": math.nan},
            {"bed_dbfs": bool(1)},
            {"bed_dbfs": -2.0},
            {"relative_db": -10.0},
            {"absolute_dbfs": -12.0},
            {"ramp_ms": 250.0},
            {"duration_ms": 800.0},
            {"ramp_ms": 600.0, "duration_ms": 1000.0},
        ):
            with pytest.raises(ValueError):
                TmrSafetyBounds(**kw).validate()
        with pytest.raises(ValueError, match="sample_rate"):
            render_tmr_cue(
                cue_id=TmrCueId.RAIN_DROP_A4,
                bounds=TmrSafetyBounds(),
                sample_rate=1000,
            )

        # 3. Open-loop sleep cueing is OFF by default and requires explicit opt-in + warning ack!
        no_opt = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={"session_type": "tmr_cue", "cue_context": "open_loop_sleep"},
        )
        assert no_opt.status_code == 422
        no_ack = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "tmr_cue",
                "cue_context": "open_loop_sleep",
                "open_loop_opt_in": True,
                "open_loop_warning_acknowledged": False,
            },
        )
        assert no_ack.status_code == 422
        # Missing plan_id for overnight open_loop_sleep is refused fail-closed (422).
        unbound_open = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "tmr_cue",
                "cue_context": "open_loop_sleep",
                "open_loop_opt_in": True,
                "open_loop_warning_acknowledged": True,
                "sample_rate": 8000,
            },
        )
        assert unbound_open.status_code == 422

        # Save an explicit opted-in open_loop plan and bind overnight render to it.
        open_plan = client.post(
            "/api/v1/sleep/tmr/plans",
            json={
                "cue_id": "soft_chime_c4",
                "learning_label": "Open loop overnight",
                "mode": "open_loop",
                "open_loop_opt_in": True,
                "open_loop_warning_acknowledged": True,
            },
        )
        assert open_plan.status_code == 200
        opted_in = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "tmr_cue",
                "plan_id": open_plan.json()["plan_id"],
                "cue_context": "open_loop_sleep",
                "open_loop_opt_in": True,
                "open_loop_warning_acknowledged": True,
                "sample_rate": 8000,
            },
        )
        assert opted_in.status_code == 200
        assert opted_in.headers["x-fluctara-sleep-evidence-class"] == TMR_EVIDENCE_CLASS
        assert opted_in.headers["x-fluctara-sleep-slice-seconds"] == "2.000000"

        # Direct controller open-loop verification.
        ctrl = TmrReplayController()
        d_off = ctrl.evaluate_open_loop()
        assert not d_off.admitted and d_off.veto_reason == "open_loop_disabled_by_default"
        d_unack = ctrl.evaluate_open_loop(opt_in=True, warning_acknowledged=False)
        assert not d_unack.admitted and d_unack.veto_reason == "open_loop_warning_unacknowledged"
        d_ok = ctrl.evaluate_open_loop(opt_in=True, warning_acknowledged=True)
        assert d_ok.admitted and d_ok.veto_reason == "none"
        assert d_ok.evidence_class == TMR_EVIDENCE_CLASS
        assert d_ok.warning == TMR_OPEN_LOOP_WARNING
        assert d_ok.to_dict()["effective_peak_dbfs"] <= TMR_MAX_ABSOLUTE_DBFS
        assert d_ok.to_dict()["ramp_ms"] >= TMR_MIN_RAMP_MS
        assert ctrl.gate is not None
    finally:
        engine.dispose()


def test_tmr_plan_arousal_veto_sealing_and_erasure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TMR plans enforce PUR-BIOMETRIC, veto alpha spikes, seal recall, and erase cleanly."""
    holder = {"user_id": "alice"}
    client, factory, engine = _sleep_client(
        tmp_path, monkeypatch, user_holder=holder, seal_key=True
    )
    try:
        # 1. Catalogue & default empty plan list.
        initial = client.get("/api/v1/sleep/tmr/plans")
        assert initial.status_code == 200
        body = initial.json()
        assert body["plans"] == []
        assert body["evidence_class"] == TMR_EVIDENCE_CLASS
        assert body["safety_bounds"]["max_relative_db"] == TMR_MAX_RELATIVE_DB
        assert body["safety_bounds"]["max_absolute_dbfs"] == TMR_MAX_ABSOLUTE_DBFS
        assert body["safety_bounds"]["min_ramp_ms"] == TMR_MIN_RAMP_MS
        assert len(body["cues"]) == 4

        # 2. Blank label or open-loop without opt-in/ack is refused 422.
        assert (
            client.post("/api/v1/sleep/tmr/plans", json={"learning_label": "   "}).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/sleep/tmr/plans",
                json={"learning_label": "Piano arpeggio", "mode": "open_loop"},
            ).status_code
            == 422
        )

        # 3. Create default gated_eeg plan + explicit opted-in open_loop plan.
        gated_resp = client.post(
            "/api/v1/sleep/tmr/plans",
            json={"cue_id": "soft_chime_c4", "learning_label": "Mandarin tone vocabulary"},
        )
        assert gated_resp.status_code == 200, gated_resp.text
        plan = gated_resp.json()
        plan_id = plan["plan_id"]
        assert plan["mode"] == "gated_eeg"
        assert plan["open_loop_opt_in"] is False
        assert plan["open_loop_warning"] is None

        open_resp = client.post(
            "/api/v1/sleep/tmr/plans",
            json={
                "cue_id": "harmonic_bell_e4",
                "learning_label": "Chopin etude",
                "mode": "open_loop",
                "open_loop_opt_in": True,
                "open_loop_warning_acknowledged": True,
            },
        )
        assert open_resp.status_code == 200
        assert open_resp.json()["open_loop_warning"] == TMR_OPEN_LOOP_WARNING

        # 4. Evaluate-gate requires PUR-BIOMETRIC consent (403 before grant).
        fs = 256.0
        n_clean = int(fs * 65.0)
        t_clean = np.arange(n_clean, dtype=np.float64) / fs
        delta_uv = (55.0 * np.sin(2.0 * np.pi * 1.0 * t_clean)).tolist()

        _grant_biometric_choice("alice", granted=False)
        denied = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": delta_uv, "sample_rate_hz": fs},
        )
        assert denied.status_code == 403

        # Grant PUR-BIOMETRIC -> sustained 65 s slow-wave delta admits cue under server policy!
        _grant_biometric_choice("alice", granted=True)
        admitted_gate = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": delta_uv, "sample_rate_hz": fs},
        )
        assert admitted_gate.status_code == 200, admitted_gate.text
        gate_ok = admitted_gate.json()
        assert gate_ok["admitted"] is True
        assert gate_ok["veto_reason"] == "none"
        assert gate_ok["gate_snapshot"]["stage"] in {"n2", "n3"}

        # Inject 10 Hz alpha arousal spike -> immediate arousal veto halt!
        n_alpha = int(fs * 2.0)
        t_alpha = np.arange(n_alpha, dtype=np.float64) / fs
        alpha_spike = (48.0 * np.sin(2.0 * np.pi * 10.0 * t_alpha)).tolist()
        vetoed = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
            json={"eeg_uv": alpha_spike, "sample_rate_hz": fs},
        )
        assert vetoed.status_code == 200, vetoed.text
        gate_veto = vetoed.json()
        assert gate_veto["admitted"] is False
        assert gate_veto["veto_reason"] == "alpha_micro_arousal"
        assert gate_veto["gate_snapshot"]["cooldown_remaining_s"] > 0.0

        # Mismatched IMU length returns 422; missing plan returns 404.
        assert (
            client.post(
                f"/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate",
                json={"eeg_uv": [1.0, 2.0], "imu_delta_g": [0.0]},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/sleep/tmr/plans/missingplan/evaluate-gate",
                json={"eeg_uv": [1.0, 2.0]},
            ).status_code
            == 404
        )

        # Direct controller input validation.
        ctrl = TmrReplayController()
        with pytest.raises(ValueError, match="at least one sample"):
            ctrl.evaluate_gated([])
        with pytest.raises(ValueError, match="imu_delta_g"):
            ctrl.evaluate_gated([1.0, 2.0], [0.0])

        # 5. Morning recall log persists SEALED AT REST (zero plaintext in raw SQLite)!
        recall_resp = client.post(
            f"/api/v1/sleep/tmr/plans/{plan_id}/recall",
            json={
                "recall_notes": "Remembered 18 of 20 pairs vividly on waking.",
                "confidence_rating": 4,
                "sleep_disrupted": False,
            },
        )
        assert recall_resp.status_code == 200, recall_resp.text
        updated = recall_resp.json()
        assert len(updated["recall_logs"]) == 1
        assert updated["recall_logs"][0]["confidence_rating"] == 4

        with engine.connect() as conn:
            raw_rows = conn.execute(
                sql_text("SELECT data_json FROM generic_store WHERE entity_type = :et"),
                {"et": "tmr_plan"},
            ).fetchall()
        assert len(raw_rows) == 2
        for (raw_json,) in raw_rows:
            assert raw_json.startswith(SEALED_PAYLOAD_PREFIX)
            assert "Mandarin tone vocabulary" not in raw_json
            assert "Remembered 18 of 20 pairs vividly" not in raw_json

        # 6. Cross-account isolation: bob gets empty list and 404 on alice's plan.
        holder["user_id"] = "bob"
        _grant_biometric_choice("bob", granted=True)
        assert client.get("/api/v1/sleep/tmr/plans").json()["plans"] == []
        assert (
            client.post(
                f"/api/v1/sleep/tmr/plans/{plan_id}/recall",
                json={"recall_notes": "intrusion", "confidence_rating": 1},
            ).status_code
            == 404
        )
        assert client.delete(f"/api/v1/sleep/tmr/plans/{plan_id}").status_code == 404

        # 7. Owner deletion + account-wide GenericStoreRightsAdapter export & erasure.
        holder["user_id"] = "alice"
        del_resp = client.delete(f"/api/v1/sleep/tmr/plans/{plan_id}")
        assert del_resp.status_code == 200 and del_resp.json()["deleted"] is True
        assert client.delete(f"/api/v1/sleep/tmr/plans/{plan_id}").status_code == 404

        with factory() as db:
            adapter = GenericStoreRightsAdapter(db)
            exported = adapter.process(RightsOperation.ACCESS, "alice", "job-exp")
            assert exported.record_count == 1
            erased = adapter.process(RightsOperation.ERASURE, "alice", "job-era")
            assert erased.record_count == 1
        assert client.get("/api/v1/sleep/tmr/plans").json()["plans"] == []
    finally:
        engine.dispose()


def test_tmr_store_memory_validation_and_conflict_edges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover in-memory ORMSleepStore TMR CRUD, full recall limit, CAS conflict, and validators."""
    # Direct validator boundary checks.
    with pytest.raises(ValueError, match="learning_label"):
        validate_tmr_plan_input(
            cue_id="soft_chime_c4",
            learning_label="   ",
            mode="gated_eeg",
            open_loop_opt_in=False,
            open_loop_warning_acknowledged=False,
            bounds=TmrSafetyBounds(),
        )
    with pytest.raises(ValueError, match="Open-loop TMR"):
        validate_tmr_plan_input(
            cue_id="soft_chime_c4",
            learning_label="Topic",
            mode="open_loop",
            open_loop_opt_in=True,
            open_loop_warning_acknowledged=False,
            bounds=TmrSafetyBounds(),
        )
    with pytest.raises(ValueError, match="recall_notes"):
        validate_tmr_recall_input(
            recall_notes="x" * 8001, confidence_rating=3, sleep_disrupted=False
        )
    with pytest.raises(ValueError, match="confidence_rating"):
        validate_tmr_recall_input(recall_notes="ok", confidence_rating=True, sleep_disrupted=False)
    with pytest.raises(ValueError, match="sleep_disrupted"):
        validate_tmr_recall_input(
            recall_notes="ok",
            confidence_rating=3,
            sleep_disrupted=cast(bool, "no"),
        )

    # No-DB in-memory store CRUD + full recall cap.
    mem = ORMSleepStore(db=None)
    created = mem.create_tmr_plan(
        cue_id="rain_drop_a4", learning_label="French verbs", owner="mem-user"
    )
    pid = created["plan_id"]
    assert mem.get_tmr_plan(pid, owner="mem-user") is not None
    assert mem.get_tmr_plan("missing", owner="mem-user") is None
    assert len(mem.list_tmr_plans(owner="mem-user")) == 1
    assert (
        mem.log_tmr_recall("missing", recall_notes="x", confidence_rating=2, owner="mem-user")
        is None
    )
    logged = mem.log_tmr_recall(
        pid, recall_notes="Good recall", confidence_rating=5, owner="mem-user"
    )
    assert logged is not None and len(logged["recall_logs"]) == 1
    # Fill recall logs to MAX_TMR_RECALL_LOGS and verify overflow raises SleepRecordConflict.
    raw = mem._load_session("tmr_plan", pid, "mem-user")
    assert raw is not None
    raw["recall_logs"] = [{"log_id": str(i)} for i in range(MAX_TMR_RECALL_LOGS)]
    mem._store("tmr_plan", pid, raw, user_id="mem-user")
    with pytest.raises(SleepRecordConflict, match="Morning recall log document is full"):
        mem.log_tmr_recall(pid, recall_notes="overflow", confidence_rating=3, owner="mem-user")
    assert mem.delete_tmr_plan(pid, owner="mem-user") is True
    assert mem.delete_tmr_plan(pid, owner="mem-user") is False

    # SQLite DB CAS conflict on concurrent mutation of a TMR plan.
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "cas.db"), connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with factory() as s1, factory() as s2:
            store1 = ORMSleepStore(db=s1)
            plan = store1.create_tmr_plan(
                cue_id="soft_chime_c4", learning_label="CAS test", owner="u1"
            )
            pid_db = plan["plan_id"]
            # Simulate concurrent mutation between read and CAS UPDATE via a second session.
            orig_encode = store1._encode_payload

            def _interleave(payload: Any) -> str:
                """Modify the row from a second session right before CAS UPDATE executes."""
                row2 = s2.query(GenericStore).filter(GenericStore.entity_id == pid_db).first()
                assert row2 is not None
                row2.data_json = "{}"
                s2.commit()
                return orig_encode(payload)

            monkeypatch.setattr(store1, "_encode_payload", _interleave)
            with pytest.raises(SleepRecordConflict, match="Record changed concurrently"):
                store1.log_tmr_recall(pid_db, recall_notes="race", confidence_rating=3, owner="u1")
    finally:
        engine.dispose()
