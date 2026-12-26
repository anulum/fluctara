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
import shutil
import subprocess
import sys
from pathlib import Path

import coverage
import pytest


def _search_path(folder: Path, installation: str) -> str:
    """Build an isolated dependency path without modifying the installed SDK."""
    paths = []
    for index, entry in enumerate(sys.path):
        root = Path(entry).resolve()
        if (root / "brainflow").is_dir() or any(root.glob("brainflow-*.dist-info")):
            view = folder / str(index)
            view.mkdir()
            for item in root.iterdir():
                if item.name == "brainflow" and installation != "unversioned":
                    if installation == "missing-library":
                        # Keep the installed Python loader, withholding only its native libraries.
                        package = view / item.name
                        package.mkdir()
                        for source in item.glob("*.py"):
                            shutil.copyfile(source, package / source.name)
                    continue
                if installation in {"absent", "unversioned"} and item.match(
                    "brainflow-*.dist-info"
                ):
                    continue
                (view / item.name).symlink_to(item, target_is_directory=item.is_dir())
            root = view
        paths.append(str(root))
    return os.pathsep.join(paths)


@pytest.mark.parametrize(
    "installation", ["absent", "metadata-only", "missing-library", "unversioned"]
)
def test_brainflow_unavailable(tmp_path: Path, installation: str) -> None:
    """An absent or incomplete installation must never enable hardware or replay."""
    env = {**os.environ, "PYTHONPATH": _search_path(tmp_path, installation)}
    command = [sys.executable, "-B", "-P", "-S"]
    measured = coverage.Coverage.current()
    if measured is not None:
        env["COVERAGE_FILE"] = str(measured.get_option("run:data_file"))
        command.extend(["-m", "coverage", "run", "--parallel-mode"])
    result = subprocess.run(
        [*command, __file__, installation],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "Exception ignored" not in result.stderr
    assert str(tmp_path) not in result.stderr
    if installation != "absent":
        # The parent still has a working SDK and can resolve the same board.
        from fluctara.devices.neuro.brainflow_adapter import describe_brainflow_presets

        assert describe_brainflow_presets(0)


def _check_devices(installation: str) -> None:
    """Check the same public operations with and without residual version metadata."""
    missing_library = installation == "missing-library"
    unversioned = installation == "unversioned"
    has_binding = missing_library or unversioned
    assert (importlib.util.find_spec("brainflow") is not None) == has_binding
    from fluctara.contracts.device_bench import DeviceSessionCapture, EvidenceTier
    from fluctara.devices.bench.replay import replay_brainflow_capture
    from fluctara.devices.bench.session import record_brainflow_session, synthetic_board_stand_in
    from fluctara.devices.catalog import DEVICE_CATALOG, SYNTHETIC_BOARD_ID, DeviceType
    from fluctara.devices.errors import BrainFlowVersionUnauditedError, DeviceNotIntegratedError
    from fluctara.devices.neuro import brainflow_adapter as sdk
    from fluctara.devices.orchestrator import DeviceOrchestrator

    expected = None if installation in {"absent", "unversioned"} else sdk.AUDITED_BRAINFLOW_VERSION
    assert sdk.read_installed_brainflow_version() == sdk.INSTALLED_BRAINFLOW_VERSION == expected
    assert sdk.HAS_BRAINFLOW is has_binding
    assert ("brainflow.board_shim" in sys.modules) == has_binding
    if not has_binding:
        assert (OSError,) == sdk._TRANSPORT_ERRORS
    assert sdk.describe_brainflow_presets(0) == []
    assert bool(sdk.describe_brainflow_presets(SYNTHETIC_BOARD_ID)) is unversioned

    manager = DeviceOrchestrator()
    entries = manager.list_brainflow_recordings()
    assert {row["board_id"] for row in entries} == set(sdk.PINNED_HARDWARE_IDS)
    assert all(row["presets"] == [] and row["reason"] for row in entries)
    info = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
    assert info.server_connectable
    cyton = next(row for row in entries if row["board_id"] == info.board_id)
    assert "BrainFlow is unavailable" in cyton["reason"]

    def message(absent: str) -> str:
        return "brainflow unusable" if missing_library else absent

    adapter = sdk.BrainFlowAdapter(info)
    if unversioned:
        # The native controller works, but its scaling has no distribution version.
        from brainflow.board_shim import BoardShim, BrainFlowInputParams

        board = BoardShim(SYNTHETIC_BOARD_ID, BrainFlowInputParams())
        simulated = sdk.BrainFlowAdapter(synthetic_board_stand_in(info))
        simulated.connect()
        try:
            assert board.is_prepared()
        finally:
            simulated.disconnect()
        assert not board.is_prepared()
        with pytest.raises(BrainFlowVersionUnauditedError) as refused:
            adapter.connect(serial_port="/dev/null")
        assert refused.value.installed is None
        with pytest.raises(BrainFlowVersionUnauditedError):
            manager.connect(info.device_type, owner="alice", serial_port="/dev/null")
        bench_error = "BrainFlow distribution version"
    else:
        with pytest.raises(RuntimeError, match=message("brainflow not installed")) as failure:
            adapter.connect(serial_port="/dev/null")
        assert not isinstance(failure.value, DeviceNotIntegratedError)
        assert "fluctara[devices]" in str(failure.value)
        if missing_library:
            assert isinstance(failure.value.__cause__, FileNotFoundError)
            assert "BoardController" in str(failure.value.__cause__)
            assert str(failure.value.__cause__) not in str(failure.value)
        with pytest.raises(RuntimeError, match=message("brainflow not installed")):
            manager.connect(
                info.device_type,
                owner="alice",
                capability_device_id="device_alpha",
                serial_port="/dev/null",
            )
        bench_error = message("brainflow is required for bench sessions")
        with pytest.raises(RuntimeError, match=bench_error):
            synthetic_board_stand_in(info)
    assert adapter.is_connected is False
    assert adapter.is_streaming is False
    assert manager.status()["connections"] == {}
    with pytest.raises(RuntimeError, match=bench_error):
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
    if unversioned:
        assert not board.is_prepared()
        with pytest.raises(BrainFlowVersionUnauditedError):
            replay_brainflow_capture(capture, info)
    else:
        with pytest.raises(RuntimeError, match=message("brainflow is required to replay")):
            replay_brainflow_capture(capture, info)


if __name__ == "__main__":
    _check_devices(sys.argv[1])
