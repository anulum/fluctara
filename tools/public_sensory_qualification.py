# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensory hardware evidence
"""Shared hardware record policy for the Sensory guide and laboratory."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Final, TypedDict
from urllib.parse import urlsplit

from fluctara.devices.catalog import DeviceCategory, DeviceInfo, DeviceType, IntegrationStatus


class _BenchLimits(TypedDict):
    """Prespecified maxima in the units shown on each device card."""

    latency_p99_max_ms: float
    jitter_max_ms: float
    packet_loss_max_pct: float
    sample_rate_drift_max_ppm: float
    target_tier: str


#: Prespecified hardware bench acceptance targets by device category.
BENCH_GATES_BY_CATEGORY: Final[Mapping[str, _BenchLimits]] = {
    DeviceCategory.EEG.value: {
        "latency_p99_max_ms": 40.0,
        "jitter_max_ms": 2.0,
        "packet_loss_max_pct": 0.1,
        "sample_rate_drift_max_ppm": 250,
        "target_tier": "Tier 1 sub-cycle phase lock (<40 ms)",
    },
    DeviceCategory.HR.value: {
        "latency_p99_max_ms": 150.0,
        "jitter_max_ms": 5.0,
        "packet_loss_max_pct": 0.5,
        "sample_rate_drift_max_ppm": 500,
        "target_tier": "Tier 1 RSA / Tier 2 macro control",
    },
    DeviceCategory.BIOFEEDBACK.value: {
        "latency_p99_max_ms": 150.0,
        "jitter_max_ms": 8.0,
        "packet_loss_max_pct": 0.5,
        "sample_rate_drift_max_ppm": 500,
        "target_tier": "Tier 2 autonomic & breath pacing",
    },
    DeviceCategory.FNIRS.value: {
        "latency_p99_max_ms": 250.0,
        "jitter_max_ms": 15.0,
        "packet_loss_max_pct": 1.0,
        "sample_rate_drift_max_ppm": 1000,
        "target_tier": "Tier 2 slow haemodynamic context",
    },
    DeviceCategory.WEARABLE.value: {
        "latency_p99_max_ms": 500.0,
        "jitter_max_ms": 25.0,
        "packet_loss_max_pct": 1.0,
        "sample_rate_drift_max_ppm": 1000,
        "target_tier": "Tier 2 recovery & session context",
    },
    DeviceCategory.METABOLIC.value: {
        "latency_p99_max_ms": 5000.0,
        "jitter_max_ms": 100.0,
        "packet_loss_max_pct": 2.0,
        "sample_rate_drift_max_ppm": 2000,
        "target_tier": "Slow session metadata only",
    },
    DeviceCategory.HAPTIC.value: {
        "latency_p99_max_ms": 40.0,
        "jitter_max_ms": 3.0,
        "packet_loss_max_pct": 0.1,
        "sample_rate_drift_max_ppm": 250,
        "target_tier": "Tier 1 somatic actuation (<40 ms)",
    },
}

CLOUD_IMPORTS: Final[Mapping[DeviceType, str]] = {
    DeviceType.FITBIT: "Google Health",
    DeviceType.OURA_RING: "Oura",
    DeviceType.WHOOP_BAND: "WHOOP",
    DeviceType.WITHINGS: "Withings",
}


SHA256_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")


def is_safe_record_url(url: str) -> bool:
    """Accept a local evidence path or an HTTPS reference with a host."""
    if not url or "\\" in url or not url.isprintable() or any(c.isspace() for c in url):
        return False
    if url.startswith("/"):
        return len(url) > 1 and not url.startswith("//")
    if not url.startswith("https://"):
        return False
    try:
        target = urlsplit(url)
        return bool(target.hostname) and target.username is None and target.port != 0
    except ValueError:
        return False


def _usable_metric(value: float | None, ceiling: float) -> bool:
    """Accept an omitted metric or a nonnegative JSON number within the limit."""
    return value is None or (type(value) in (int, float) and 0 <= value <= ceiling)


@dataclass(frozen=True)
class QualificationRecord:
    """Published hardware-qualification state for one catalogued device.

    Both the device guide and the laboratory read the same entry from
    the hardware records in public_sensory_content. The summary projects
    published metadata. The cited bench report holds the underlying evidence.
    """

    unit_received_date: str | None = None
    record_url: str | None = None
    qualified: bool = False
    latency_p50_ms: float | None = None
    latency_p99_ms: float | None = None
    jitter_ms: float | None = None
    packet_loss_pct: float | None = None
    tested_environment: str | None = None
    firmware_version: str | None = None
    evidence_sha256: str | None = None

    @property
    def receipt_date(self) -> str | None:
        """Return the recorded calendar date in its canonical wire format."""
        if self.unit_received_date is None:
            return None
        try:
            received = date.fromisoformat(self.unit_received_date)
        except ValueError:
            return None
        return self.unit_received_date if received.isoformat() == self.unit_received_date else None

    def _valid_measurements(self, limits: _BenchLimits) -> bool:
        """Refuse results that contradict a published limit or invert the percentiles."""
        metrics = (
            (self.latency_p50_ms, limits["latency_p99_max_ms"]),
            (self.latency_p99_ms, limits["latency_p99_max_ms"]),
            (self.jitter_ms, limits["jitter_max_ms"]),
            (self.packet_loss_pct, limits["packet_loss_max_pct"]),
        )
        labels = (self.tested_environment, self.firmware_version)
        return (
            all(_usable_metric(value, limit) for value, limit in metrics)
            and (
                self.latency_p50_ms is None
                or self.latency_p99_ms is None
                or self.latency_p50_ms <= self.latency_p99_ms
            )
            and all(label is None or label.strip() for label in labels)
        )

    @property
    def published_url(self) -> str | None:
        """Return the reference only when the public guide can use it."""
        if self.record_url is not None and is_safe_record_url(self.record_url):
            return self.record_url
        return None

    def qualifies(self, info: DeviceInfo) -> bool:
        """Check publication metadata for a physical adapter without fetching the record."""
        return (
            info.integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
            and info.device_type not in CLOUD_IMPORTS
            and self.qualified is True
            and self.published_url is not None
            and self.evidence_sha256 is not None
            and SHA256_RE.fullmatch(self.evidence_sha256) is not None
            and self._valid_measurements(BENCH_GATES_BY_CATEGORY[info.category.value])
        )
