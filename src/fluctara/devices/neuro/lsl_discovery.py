# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL source discovery
"""Find a matching Lab Streaming Layer outlet within one discovery deadline."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from fluctara.devices.neuro.lsl_runtime import pylsl, require_local_lsl

#: Maximum discovery time for either kind of inlet, in seconds.
DEFAULT_RESOLVE_TIMEOUT_S = 5.0


@dataclass(frozen=True, slots=True)
class LslDiscovery:
    """Run independent local searches with the configured time limit."""

    timeout_s: float

    def __post_init__(self) -> None:
        """Check the time budget before starting discovery.

        Raises
        ------
        ValueError
            The search has no finite, positive deadline.
        """
        if not (math.isfinite(self.timeout_s) and self.timeout_s > 0):
            raise ValueError("resolve_timeout must be a positive, finite number of seconds")

    def resolve(
        self, stream_type: str, name: str | None, *, outlet_uid: str | None = None
    ) -> pylsl.StreamInfo | None:
        """Match the type, optional name and optional outlet instance exactly on this host."""
        require_local_lsl()
        deadline = time.monotonic() + self.timeout_s
        # Keep the search terms out of network queries. One resolver receives
        # later replies while the caller reads successive local snapshots.
        resolver = pylsl.ContinuousResolver()
        delay = 0.01
        try:
            while True:
                for stream in resolver.results():
                    if stream.type() != stream_type:
                        continue
                    if name is not None and stream.name() != name:
                        continue
                    if outlet_uid is None or stream.uid() == outlet_uid:
                        return stream
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                time.sleep(min(delay, remaining))
                delay = min(delay * 2, 0.25)
        finally:
            # pylsl ties its native resolver thread to the lifetime of this handle.
            del resolver
