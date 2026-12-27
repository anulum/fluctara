# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Spire
"""Normalise Spire Stone and Health Tag breath-rate and breath-state payloads.

The catalogue records the tag as ``not_integrated``. The input comes from
outside the server. A local session opens no Bluetooth connection.
"""

from __future__ import annotations

from typing import Any

from fluctara.devices._normaliser import NormaliserSession


class SpireAdapter(NormaliserSession):
    """Convert Spire breathing measurements to the fields used by the pipeline."""

    def ingest(self, payload: dict[str, Any]) -> None:
        """Normalise one breath payload and hand it to the callback."""
        callback = self._callback
        if callback is None:
            return
        out: dict[str, Any] = {}
        if "breath_rate" in payload:
            out["breath_rate_bpm"] = payload["breath_rate"]
        if "state" in payload:
            out["breath_state"] = payload["state"]
        if out:
            callback(out)
