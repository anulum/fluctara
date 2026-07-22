# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Entrainment Engine

from __future__ import annotations

from typing import Any

import pytest

from fluctara.entrainment.runner import _HAS_RUST

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")


def _make() -> Any:
    from fluctara.entrainment.runner import ProtocolRunner

    return ProtocolRunner("instant_calm")


def test_initial_state_idle() -> None:
    eng = _make()
    assert eng.state == "idle"
    assert eng.progress == pytest.approx(0.0)
    assert eng.snapshot() is None


def test_protocol_metadata() -> None:
    eng = _make()
    assert eng.protocol_id == "instant_calm"
    assert eng.name == "Instant Calm"
    assert eng.category == "relaxation"
    assert eng.phase_count == 3
    assert eng.duration_s == pytest.approx(600.0)


def test_start_transitions_to_running() -> None:
    eng = _make()
    eng.start()
    assert eng.state == "running"
    snap = eng.snapshot()
    assert snap is not None
    assert snap["phase_index"] == 0
    assert snap["beat_hz"] > 0


def test_tick_advances_session() -> None:
    eng = _make()
    eng.start()
    eng.tick(60.0)
    snap = eng.snapshot()
    assert snap["session_elapsed_s"] == pytest.approx(60.0)
    assert eng.progress > 0


def test_tick_advances_phase() -> None:
    eng = _make()
    eng.start()
    eng.tick(130.0)
    snap = eng.snapshot()
    assert snap["phase_index"] == 1


def test_pause_and_resume() -> None:
    eng = _make()
    eng.start()
    eng.tick(10.0)
    eng.pause()
    assert eng.state == "paused"
    eng.tick(1000.0)
    s1 = eng.snapshot()
    eng.resume()
    assert eng.state == "running"
    eng.tick(5.0)
    s2 = eng.snapshot()
    assert s2["session_elapsed_s"] - s1["session_elapsed_s"] == pytest.approx(5.0)


def test_stop_resets() -> None:
    eng = _make()
    eng.start()
    eng.tick(200.0)
    eng.stop()
    assert eng.state == "idle"
    assert eng.progress == pytest.approx(0.0)


def test_completes_after_all_phases() -> None:
    eng = _make()
    eng.start()
    eng.tick(601.0)
    assert eng.state == "completed"
    assert eng.progress == pytest.approx(1.0)


def test_current_phase_name() -> None:
    eng = _make()
    assert eng.current_phase_name() is None
    eng.start()
    assert eng.current_phase_name() == "alpha_induction"


def test_current_target() -> None:
    eng = _make()
    assert eng.current_target() is None
    eng.start()
    target = eng.current_target()
    assert target is not None
    assert target["band"] == "alpha"
    assert target["exact_hz"] == pytest.approx(10.0)
    assert target["carrier_hz"] == pytest.approx(174.0)


def test_transition_interpolation() -> None:
    eng = _make()
    eng.start()
    eng.tick(125.0)
    snap = eng.snapshot()
    assert snap["phase_index"] == 1
    assert 8.5 < snap["beat_hz"] < 10.0


def test_list_protocols() -> None:
    from fluctara.entrainment.runner import list_protocols

    protos = list_protocols()
    assert len(protos) == 6
    ids = {p["id"] for p in protos}
    assert "deep_sleep" in ids
    assert "deep_focus" in ids
    assert "instant_calm" in ids


def test_brainwave_bands() -> None:
    from fluctara.entrainment.runner import brainwave_bands

    bands = brainwave_bands()
    assert len(bands) == 6
    names = {b["name"] for b in bands}
    assert names == {"delta", "theta", "alpha", "smr", "beta", "gamma"}
    for b in bands:
        assert b["lo_hz"] < b["hi_hz"]
        assert b["lo_hz"] <= b["center_hz"] <= b["hi_hz"]


def test_classify_frequency() -> None:
    from fluctara.entrainment.runner import classify_frequency

    assert classify_frequency(2.0) == "delta"
    assert classify_frequency(6.0) == "theta"
    assert classify_frequency(10.0) == "alpha"
    assert classify_frequency(13.5) == "smr"
    assert classify_frequency(20.0) == "beta"
    assert classify_frequency(40.0) == "gamma"
    assert classify_frequency(0.1) is None
    assert classify_frequency(150.0) is None


def test_all_protocols_runnable() -> None:
    from fluctara.entrainment.runner import ProtocolRunner, list_protocols

    for proto in list_protocols():
        eng = ProtocolRunner(proto["id"])
        eng.start()
        eng.tick(1.0)
        assert eng.state == "running"
        snap = eng.snapshot()
        assert snap is not None
        assert snap["beat_hz"] > 0
