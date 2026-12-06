# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Subsystem smoke test
"""Smoke test: verify all Fluctara subsystems are functional.

Usage:
    pip install -e ".[dev]"
    cd fluctara-rs && maturin develop --release && cd ..
    python validation/scripts/smoke_test.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from importlib import import_module


def check(label: str, fn: Callable[[], None]) -> bool:
    try:
        fn()
        print(f"  [PASS] {label}")
        return True
    except Exception as e:
        print(f"  [FAIL] {label}: {e}")
        return False


def test_python_import() -> None:
    from fluctara import __version__

    assert __version__, "version string is empty"


def test_rust_engine() -> None:
    import_module("fluctara_engine")


def test_audio_generation() -> None:
    from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, stereo_to_wav_bytes

    engine = AudioSynthesizer()
    left, right = engine.binaural(BinauralParams(), duration_s=1.0)
    assert len(left) == 44100
    wav = stereo_to_wav_bytes(left, right)
    assert wav[:4] == b"RIFF"


def test_session_store() -> None:
    from fluctara.db.sessions import SessionStore

    store = SessionStore()
    s = store.create(protocol_id="smoke_test")
    assert store.get(s.id) is not None
    assert store.delete(s.id)
    assert store.get(s.id) is None
    store.close()


def test_server_health() -> None:
    from fastapi.testclient import TestClient

    from fluctara.server import create_app

    client = TestClient(create_app())
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_entrainment_engine() -> None:
    from fluctara.entrainment.runner import ProtocolRunner

    runner = ProtocolRunner("instant_calm")
    assert runner.protocol_id == "instant_calm"
    runner.start()
    runner.tick(0.1)
    assert runner.progress >= 0.0


def test_biometrics_engine() -> None:
    from fluctara.biometrics.processing import BiometricsAnalyzer

    analyzer = BiometricsAnalyzer()
    analyzer.add_rr_interval(800.0)
    analyzer.add_rr_interval(820.0)
    assert analyzer.hrv_buffer_len() == 2


def main() -> int:
    print("Fluctara Smoke Test")
    print("=" * 40)

    results = []
    results.append(check("Python package import", test_python_import))
    results.append(check("Rust engine available", test_rust_engine))
    results.append(check("Audio generation", test_audio_generation))
    results.append(check("Session store CRUD", test_session_store))
    results.append(check("Server /health", test_server_health))
    results.append(check("Entrainment engine", test_entrainment_engine))
    results.append(check("Biometrics engine", test_biometrics_engine))

    passed = sum(results)
    total = len(results)
    print(f"\n{passed}/{total} checks passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
