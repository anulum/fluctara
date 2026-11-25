# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tinnitus Modes
"""Which tinnitus sounds are offered, and why neuromodulation is not.

Both tinnitus engines offer notched sound, masking and residual inhibition. Neither
offers ``neuromodulation`` any more:

- the compatibility engine (``/api/v3/clinical-protocols/tinnitus``) rendered it as tones
  at the matched tinnitus pitch and at half of it under 8 Hz amplitude modulation;
- the native engine (``/api/v1/protocols/tinnitus/generate``) rendered brown noise under
  the name, described as neuromodulation of the auditory cortex.

No cited protocol stood behind either. Sound aimed at or around the tinnitus pitch (an
acoustic coordinated-reset method, for example) waits for an approved, cited protocol
and a research boundary. Until then a request for the mode is refused with
:data:`NEUROMODULATION_REFUSAL`, before anything is queued or charged.
"""

from __future__ import annotations

#: The tinnitus mode both engines refuse.
WITHDRAWN_TINNITUS_MODE = "neuromodulation"

#: The reason a request for :data:`WITHDRAWN_TINNITUS_MODE` is refused.
NEUROMODULATION_REFUSAL = (
    "The neuromodulation tinnitus mode is not offered: no cited protocol for sound aimed "
    "at the tinnitus pitch has been approved. Notched sound, masking and residual "
    "inhibition remain."
)

__all__ = ["NEUROMODULATION_REFUSAL", "WITHDRAWN_TINNITUS_MODE"]
