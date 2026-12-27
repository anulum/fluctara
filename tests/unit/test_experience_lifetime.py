# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual portable processing time and cancellation qualification
"""Exercise actual elapsed time and public cross-thread cancellation without a fake clock."""

import time
from threading import Thread

import pytest

from fluctara.studio.experience_lifetime import ExperienceDeadlineExceeded, ExperienceLifetime


def test_actual_elapsed_budget_is_not_renewed_by_successful_checkpoints() -> None:
    """Repeated valid observations cannot renew the one original real monotonic interval."""
    lifetime = ExperienceLifetime(0.05)
    lifetime.checkpoint()
    time.sleep(0.06)
    with pytest.raises(ExperienceDeadlineExceeded):
        lifetime.checkpoint()


def test_explicit_cross_thread_cancellation_is_irrevocable_and_idempotent() -> None:
    """A real separate request thread fences further work without waiting for the deadline."""
    lifetime = ExperienceLifetime(120)
    lifetime.checkpoint()
    cancellation = Thread(target=lifetime.cancel)
    cancellation.start()
    cancellation.join(timeout=120)
    assert not cancellation.is_alive()
    for _ in range(2):
        with pytest.raises(ExperienceDeadlineExceeded):
            lifetime.checkpoint()
        lifetime.cancel()


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf"), -float("inf")])
def test_no_unlimited_or_absent_work_interval(seconds: float) -> None:
    """Unbounded, nonfinite and nonpositive public caller allowances refuse at activation."""
    with pytest.raises(ValueError):
        ExperienceLifetime(seconds)
