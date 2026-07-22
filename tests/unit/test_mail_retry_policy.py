# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Retry Policy Tests
"""Real-path tests for the exponential-backoff mail retry policy."""

from __future__ import annotations

from typing import Any

import pytest

from fluctara.mail.retry import MailRetryPolicy


def test_should_retry_until_max_attempts_reached() -> None:
    policy = MailRetryPolicy(max_attempts=3)
    assert policy.should_retry(1) is True
    assert policy.should_retry(2) is True
    assert policy.should_retry(3) is False
    assert policy.should_retry(4) is False


def test_delay_grows_exponentially_without_jitter() -> None:
    policy = MailRetryPolicy(
        base_delay_seconds=60.0,
        backoff_factor=2.0,
        max_delay_seconds=10_000.0,
        jitter_ratio=0.2,
    )
    assert policy.delay_seconds(1, 0.0) == pytest.approx(60.0)
    assert policy.delay_seconds(2, 0.0) == pytest.approx(120.0)
    assert policy.delay_seconds(3, 0.0) == pytest.approx(240.0)


def test_delay_is_capped_before_jitter_is_applied() -> None:
    policy = MailRetryPolicy(
        base_delay_seconds=60.0,
        backoff_factor=10.0,
        max_delay_seconds=300.0,
        jitter_ratio=0.5,
    )
    # 60 * 10**3 would be 60000s but the cap is 300s, then +50% jitter at jitter=1.
    assert policy.delay_seconds(4, 1.0) == pytest.approx(450.0)


def test_jitter_adds_a_bounded_fraction_of_the_capped_delay() -> None:
    policy = MailRetryPolicy(base_delay_seconds=100.0, jitter_ratio=0.2)
    assert policy.delay_seconds(1, 0.0) == pytest.approx(100.0)
    assert policy.delay_seconds(1, 1.0) == pytest.approx(120.0)
    assert policy.delay_seconds(1, 0.5) == pytest.approx(110.0)


def test_out_of_range_jitter_is_clamped() -> None:
    policy = MailRetryPolicy(base_delay_seconds=100.0, jitter_ratio=0.2)
    assert policy.delay_seconds(1, -5.0) == pytest.approx(100.0)
    assert policy.delay_seconds(1, 5.0) == pytest.approx(120.0)


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"max_attempts": 0}, "max_attempts"),
        ({"base_delay_seconds": 0.0}, "base_delay_seconds"),
        ({"backoff_factor": 0.5}, "backoff_factor"),
        ({"max_delay_seconds": 1.0}, "max_delay_seconds"),
        ({"jitter_ratio": 1.5}, "jitter_ratio"),
    ],
)
def test_invalid_configuration_is_rejected(kwargs: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        MailRetryPolicy(**kwargs)
