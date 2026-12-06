# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Physiological safety flight-recorder verification
"""Verify and erase exported physiological safety flight records.

The closed-loop worklet is the recorder. It writes the ring, and its erase
call clears that same ring. This module checks an exported bundle with the
same SHA-256 bytes and deletes the sealed copy kept for the account. It does
not start a second supervisor.
"""

from fluctara.safety.flight_recorder import (
    flight_bundle_count,
    forget_safety_flight_records,
    remember_flight_bundle,
    verify_flight_record_bundle,
)

__all__ = [
    "flight_bundle_count",
    "forget_safety_flight_records",
    "remember_flight_bundle",
    "verify_flight_record_bundle",
]
