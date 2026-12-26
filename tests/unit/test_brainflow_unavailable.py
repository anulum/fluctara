# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device operation without the BrainFlow SDK
"""Exercise board discovery and refusal in an interpreter without the optional SDK."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import coverage
import pytest


def _search_path(folder: Path, keep_metadata: bool) -> str:
    """Expose the installed dependencies except BrainFlow, leaving the installation intact."""
    paths = []
    for index, entry in enumerate(sys.path):
        root = Path(entry).resolve()
        if (root / "brainflow").is_dir() or any(root.glob("brainflow-*.dist-info")):
            view = folder / str(index)
            view.mkdir()
            for item in root.iterdir():
                if item.name == "brainflow":
                    continue
                if not keep_metadata and item.match("brainflow-*.dist-info"):
                    continue
                (view / item.name).symlink_to(item, target_is_directory=item.is_dir())
            root = view
        paths.append(str(root))
    return os.pathsep.join(paths)


@pytest.mark.parametrize("metadata", [False, True], ids=["absent", "metadata-only"])
def test_brainflow_unavailable(tmp_path: Path, metadata: bool) -> None:
    """An absent or incomplete installation must never enable hardware or replay."""
    env = {**os.environ, "PYTHONPATH": _search_path(tmp_path, metadata)}
    command = [sys.executable, "-B", "-P", "-S"]
    measured = coverage.Coverage.current()
    if measured is not None:
        env["COVERAGE_FILE"] = str(measured.get_option("run:data_file"))
        command.extend(["-m", "coverage", "run", "--parallel-mode"])
    result = subprocess.run(
        [*command, __file__, str(int(metadata))],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    if metadata:
        # The parent still has a working SDK and can resolve the same board.
        from fluctara.devices.neuro.brainflow_adapter import describe_brainflow_presets

        assert describe_brainflow_presets(0)


def _check_devices(metadata: bool) -> None:
    """Check the same public operations with and without residual version metadata."""
    assert importlib.util.find_spec("brainflow") is None
    from fluctara.contracts.device_bench import DeviceSessionCapture, EvidenceTier
    from fluctara.devices.bench.replay import replay_brainflow_capture
    from fluctara.devices.bench.session import record_brainflow_session, synthetic_board_stand_in
    from fluctara.devices.catalog import DEVICE_CATALOG, SYNTHETIC_BOARD_ID, DeviceType
    from fluctara.devices.errors import DeviceNotIntegratedError
    from fluctara.devices.neuro import brainflow_adapter as sdk
    from fluctara.devices.orchestrator import DeviceOrchestrator

    assert (sdk.AUDITED_BRAINFLOW_VERSION if metadata else None) == sdk.INSTALLED_BRAINFLOW_VERSION
    assert sdk.HAS_BRAINFLOW is False
    assert "brainflow.board_shim" not in sys.modules
    assert (OSError,) == sdk._TRANSPORT_ERRORS
    assert sdk.describe_brainflow_presets(0) == []
    assert sdk.describe_brainflow_presets(SYNTHETIC_BOARD_ID) == []

    manager = DeviceOrchestrator()
    entries = manager.list_brainflow_recordings()
    assert {row["board_id"] for row in entries} == set(sdk.PINNED_HARDWARE_IDS)
    assert all(row["presets"] == [] and row["reason"] for row in entries)
    info = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
    assert info.server_connectable
    cyton = next(row for row in entries if row["board_id"] == info.board_id)
    assert "BrainFlow is unavailable" in cyton["reason"]

    adapter = sdk.BrainFlowAdapter(info)
    with pytest.raises(RuntimeError, match="brainflow not installed") as failure:
        adapter.connect(serial_port="/dev/null")
    assert not isinstance(failure.value, DeviceNotIntegratedError)
    assert "fluctara[devices]" in str(failure.value)
    assert adapter.is_connected is False
    with pytest.raises(RuntimeError, match="brainflow not installed"):
        manager.connect(
            info.device_type,
            owner="alice",
            capability_device_id="device_alpha",
            serial_port="/dev/null",
        )
    assert manager.status()["connections"] == {}

    with pytest.raises(RuntimeError, match="brainflow is required for bench sessions"):
        synthetic_board_stand_in(info)
    with pytest.raises(RuntimeError, match="brainflow is required for bench sessions"):
        record_brainflow_session(
            info.device_type,
            synthetic=True,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id="unit.session.absent",
            duration_s=0.2,
            unit_serial_sha256="sha256:" + hashlib.sha256(b"session-unit").hexdigest(),
            firmware_version="v3.1.2",
            site_id="bench.unit-test",
        )
    fixture = Path(__file__).parents[1] / "fixtures" / "device_session_capture_v1.json"
    capture = DeviceSessionCapture.model_validate_json(fixture.read_bytes())
    with pytest.raises(RuntimeError, match="brainflow is required to replay"):
        replay_brainflow_capture(capture, info)


if __name__ == "__main__":
    _check_devices(bool(int(sys.argv[1])))
