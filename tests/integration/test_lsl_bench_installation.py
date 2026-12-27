# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL bench installation checks
"""Distinguish an absent LSL driver from a working driver without distribution metadata."""

from __future__ import annotations

import sys
import uuid
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path

import pytest

from fluctara.contracts.device_bench import CaptureAuthority, EvidenceTier
from fluctara.devices.bench.evidence import unit_serial_digest
from fluctara.devices.bench.replay import replay_lsl_capture
from fluctara.devices.bench.session import LSL_RUNTIME_ID, record_lsl_session
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.extras import INSTALL_DEVICE_PACKAGES
from tests.device_driver_installation import check_installation
from tests.integration.lsl_bench_outlet import record_from_outlet


@pytest.mark.parametrize("installation", ["absent", "unversioned"])
def test_lsl_bench_installation(tmp_path: Path, installation: str) -> None:
    """Check import, recording and diagnostics in an isolated Python installation."""
    config = tmp_path / "lsl.cfg"
    config.write_text(
        "[ports]\nIPv6 = disable\n[multicast]\nResolveScope = machine\nListenAddress = 127.0.0.1\n"
        f"[lab]\nSessionID = bench-{uuid.uuid4().hex}\n[log]\nlevel = -1\n",
        encoding="utf-8",
    )
    check_installation(
        tmp_path,
        installation,
        __file__,
        driver="pylsl",
        timeout=120,
        LSLAPICFG=str(config),
    )


def _check_absent_driver() -> None:
    """Refuse even a synthetic recording with actionable installation guidance."""
    assert find_spec("pylsl") is None
    with pytest.raises(RuntimeError, match="pylsl is required") as refusal:
        record_lsl_session(
            DeviceType.LSL_STREAM,
            synthetic=True,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id="bad.lsl",
            duration_s=0.2,
            unit_serial_sha256=unit_serial_digest("X"),
            firmware_version="v1",
            site_id="bench.x",
        )
    assert (
        str(refusal.value) == f"pylsl is required for LSL bench sessions. {INSTALL_DEVICE_PACKAGES}"
    )


def _check_unversioned_driver() -> None:
    """A working outlet can still supply a verifiable recording with an unknown version."""
    import pylsl

    name = f"fluctara-pkg-bench-{uuid.uuid4().hex}"
    info = pylsl.StreamInfo(name, "EEG", 1, 256.0, "float32", f"{name}-src")
    capture = record_from_outlet(info, [[1.0]] * 8, case="pkg")
    assert capture.authority is CaptureAuthority.LIVE_HARDWARE
    assert capture.target.runtime_id == LSL_RUNTIME_ID
    assert capture.target.runtime_version == "unknown"
    assert capture.packets
    assert replay_lsl_capture(capture, DEVICE_CATALOG[DeviceType.LSL_STREAM]).matches


if __name__ == "__main__":
    with pytest.raises(PackageNotFoundError):
        version("pylsl")
    if sys.argv[1] == "absent":
        _check_absent_driver()
    else:
        assert sys.argv[1] == "unversioned"
        _check_unversioned_driver()
