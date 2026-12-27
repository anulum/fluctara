# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Emotibit
"""Normalise EmotiBit EDA, PPG, temperature and acceleration payloads.

The compatibility routes use this class for their simulated EmotiBit.
It accepts data already received elsewhere and opens no LSL or OSC link.
"""

from __future__ import annotations

from typing import Any

from fluctara.devices._normaliser import NormaliserSession


class EmotiBitAdapter(NormaliserSession):
    """Convert EmotiBit measurements to the fields used by the pipeline."""

    def ingest(self, payload: dict[str, Any]) -> None:
        """Process incoming EmotiBit OSC data into normalised format."""
        callback = self._callback
        if callback is None:
            return
        out: dict[str, Any] = {}
        if "eda" in payload:
            out["eda_us"] = payload["eda"]
        if "ppg_ir" in payload:
            out["ppg_ir"] = payload["ppg_ir"]
        if "temp_c" in payload:
            out["skin_temp_c"] = payload["temp_c"]
        if "accel" in payload:
            out["accel_g"] = payload["accel"]
        if out:
            callback(out)
