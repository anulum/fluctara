# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Browser sensors of a socket and the messages that may wait
"""Know which messages of a sensor socket may wait for a device or the payment provider.

The first frame of a sensor asks for the plan; the many that follow do not. Only a message
that may wait goes to the threads of :mod:`fluctara.platform.waiting_threads`.
"""

from __future__ import annotations

from typing import Any

from fluctara.api.v1.device_allowance import SensorSources
from fluctara.contracts.frames import SourceIdentity
from fluctara.platform.waiting_threads import run_waiting


class SocketSensors(SensorSources):
    """The browser sensors of one socket, which knows when a message has to wait."""

    async def refusal_beside(self, source: SourceIdentity) -> dict[str, str] | None:
        """Ask :meth:`refusal` in a waiting thread, or answer at once for an admitted source.

        Parameters
        ----------
        source : SourceIdentity
            Source that the frame names.

        Returns
        -------
        dict[str, str] | None
            Error frame with the reason, or None for a simulated or admitted source.
        """
        if source.simulated or source.source_id in self._admitted:
            return None
        return await run_waiting(self.refusal, source)

    def may_wait(self, message: dict[str, Any]) -> bool:
        """Say whether a message of ``/ws/devices`` may wait for a device or the provider.

        Parameters
        ----------
        message : dict[str, Any]
            Decoded message, not checked yet.

        Returns
        -------
        bool
            True to connect or disconnect a device, and for the first frame of a sensor,
            which asks for the plan.
        """
        action = message.get("action")
        if action != "ingest_frame":
            return action in ("connect", "disconnect")
        frame = message.get("frame")
        source = frame.get("source") if isinstance(frame, dict) else None
        if not isinstance(source, dict) or source.get("simulated") is True:
            return False
        name = source.get("source_id")
        return isinstance(name, str) and name not in self._admitted
