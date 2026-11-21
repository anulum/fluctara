# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Monitoring trends with and without the compiled engine
"""The continuous monitor reports the same trends with and without the compiled engine.

Each recording is fed to a monitoring session on the engine and on the Python floor; the
reported trends (metric, direction, change, start and current value) must be identical.
Defined only where the engine is installed.
"""

from __future__ import annotations

import random

import pytest

import fluctara.intelligence.monitor as monitor
from fluctara.intelligence.monitor import BiometricSample, ContinuousMonitor, TrendResult

if monitor._HAS_RUST:
    draws = random.Random(4)
    RECORDINGS: dict[str, list[dict[str, float]]] = {
        "improving recovery": [
            {
                "hrv_rmssd": 30.0 + 2.0 * k,
                "hrv_sdnn": 40.0 + k,
                "heart_rate": 70.0 - 0.5 * k,
                "stress_level": 50.0 - k,
                "coherence": 0.4 + 0.02 * k,
            }
            for k in range(10)
        ],
        "noisy readings": [
            {
                "hrv_rmssd": draws.uniform(20.0, 60.0),
                "hrv_sdnn": draws.uniform(20.0, 80.0),
                "heart_rate": draws.uniform(55.0, 95.0),
                "stress_level": draws.uniform(10.0, 90.0),
                "coherence": draws.uniform(0.1, 0.9),
            }
            for _ in range(15)
        ],
        "missing readings": [
            {
                "hrv_rmssd": 0.0 if k % 4 == 0 else 35.0 + k,
                "hrv_sdnn": 45.0,
                "heart_rate": 65.0 + k,
                "stress_level": 40.0,
                "coherence": 0.0 if k < 3 else 0.6,
            }
            for k in range(12)
        ],
    }

    def _trends(
        monkeypatch: pytest.MonkeyPatch, native: bool, readings: list[dict[str, float]]
    ) -> list[TrendResult]:
        """Return the trends of one monitoring session on one implementation."""
        monkeypatch.setattr(monitor, "_HAS_RUST", native)
        watcher = ContinuousMonitor()
        session = watcher.start_session("account")
        for k, reading in enumerate(readings):
            sample = BiometricSample(timestamp=float(k), source="strap", **reading)
            watcher.add_sample(session.session_id, sample, user_id="account")
        return watcher.get_trends(session.session_id, "account")

    @pytest.mark.parametrize("name", sorted(RECORDINGS))
    def test_both_implementations_report_the_same_trends(
        monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        """Metric, direction, change, start and current value are identical."""
        native = _trends(monkeypatch, True, RECORDINGS[name])
        assert native
        assert _trends(monkeypatch, False, RECORDINGS[name]) == native
