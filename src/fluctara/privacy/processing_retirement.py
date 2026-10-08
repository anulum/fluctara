# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Processing retirement under retention holds
"""Allow domains to retire optional work without erasing held personal records."""

from typing import Protocol, runtime_checkable


@runtime_checkable
class HeldProcessingRetirement(Protocol):
    """Optional domain capability separate from the component's content erasure."""

    def retire_held_processing(self, subject_id: str) -> None:
        """Fence and stop optional processing while preserving all retained content."""
        ...


def retire_processing_under_hold(adapter: object, subject_id: str) -> None:
    """Invoke a declared retirement capability before accepting a retained receipt.

    Ordinary adapters have no additional action. A capable adapter's refusal
    propagates to the coordinator's existing failed-component journal boundary;
    a hold must never turn a failed processing retirement into claimed success.
    """
    if isinstance(adapter, HeldProcessingRetirement):
        adapter.retire_held_processing(subject_id)
