# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio export local runtime harness unit tests
"""Unit tests for mountinfo scratch selection, private cleanup, and stream preflight."""

from __future__ import annotations

import os
import tempfile
import types
from collections.abc import Sequence
from pathlib import Path

import pytest

from tests.e2e.serve_audio_runtime import (
    allocate_private_scratch_dir,
    choose_scratch_parent,
    durable_device_ids,
    preflight_studio_export_runtime,
    read_mountinfo,
    select_durable_scratch_parent,
)

FIXTURE_MOUNTINFO = "\n".join(
    (
        "28 1 8:5 / / rw,relatime shared:1 - ext4 /dev/sda5 rw",
        "29 28 0:42 / /tmp rw,nosuid,nodev shared:2 - tmpfs tmpfs rw",
        "30 28 8:17 / /media/anulum/GOTM rw,relatime shared:3 - ext4 /dev/sdb1 rw",
        "31 28 259:2 / /mnt/data rw,relatime shared:4 - xfs /dev/nvme0n1p2 rw",
        "32 28 7:0 / /tmp/loop-work rw,nosuid,nodev - ext4 /dev/loop0 rw",
    )
)


def _fake_stat(major: int, minor: int) -> os.stat_result:
    dev = os.makedev(major, minor)
    return os.stat_result((0o040700, 1, dev, 1, 0, 0, 4096, 0.0, 0.0, 0.0))


def test_durable_device_ids_extracts_persistent_filesystems_and_bounds_size() -> None:
    """Only persistent block/journaled filesystems qualify; oversized mountinfo refuses."""
    assert durable_device_ids(FIXTURE_MOUNTINFO) == {"8:5", "8:17", "259:2", "7:0"}
    with pytest.raises(RuntimeError, match="verification bound"):
        durable_device_ids("x" * 262145)


def test_select_durable_scratch_parent_skips_root_and_tmpfs_for_separate_ext4() -> None:
    """When TMPDIR is on / or tmpfs, selection falls back to the separate ext4 mount."""
    devices = {
        Path("/"): _fake_stat(8, 5),
        Path("/tmp"): _fake_stat(8, 5),
        Path("/volatile"): _fake_stat(0, 42),
        Path("/media/anulum/GOTM"): _fake_stat(8, 17),
    }
    chosen = select_durable_scratch_parent(
        (
            Path("relative/output"),
            Path("/symlink-leaf"),
            Path("/tmp"),
            Path("/volatile/sub"),
            Path("/media/anulum/GOTM/repo/output/e2e-runtime"),
        ),
        mountinfo=FIXTURE_MOUNTINFO,
        stat_fn=lambda path: devices[path],
        exists_fn=lambda path: path in devices,
        is_symlink_fn=lambda path: path == Path("/symlink-leaf"),
    )
    assert chosen == Path("/media/anulum/GOTM/repo/output/e2e-runtime")


def test_select_durable_scratch_parent_keeps_loop_mounted_tmpdir_first() -> None:
    """When TMPDIR is already on a non-root ext4 loop mount, it wins over fallback paths."""
    devices = {
        Path("/"): _fake_stat(8, 5),
        Path("/tmp/loop-work"): _fake_stat(7, 0),
        Path("/mnt/data"): _fake_stat(259, 2),
    }
    chosen = select_durable_scratch_parent(
        (Path("/tmp/loop-work/sub"), Path("/mnt/data/output")),
        mountinfo=FIXTURE_MOUNTINFO,
        stat_fn=lambda path: devices[path],
        exists_fn=lambda path: path in devices,
        is_symlink_fn=lambda _path: False,
    )
    assert chosen == Path("/tmp/loop-work/sub")


def test_select_durable_scratch_parent_refuses_when_nothing_is_suitable() -> None:
    """Single-partition root + tmpfs hosts get an explicit setup error instead of HTTP 503."""
    devices = {
        Path("/"): _fake_stat(8, 5),
        Path("/tmp"): _fake_stat(0, 42),
    }
    with pytest.raises(RuntimeError, match="persistent non-root filesystem"):
        select_durable_scratch_parent(
            (Path("/nonexistent/child"), Path("/tmp")),
            mountinfo=FIXTURE_MOUNTINFO,
            stat_fn=lambda path: devices.get(path, _fake_stat(8, 5)),
            exists_fn=lambda path: path == Path("/tmp"),
            is_symlink_fn=lambda _path: False,
        )


def test_preflight_studio_export_runtime_checks_streams_and_host_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preflight names maturin develop without building and checks host binaries."""
    with pytest.raises(
        RuntimeError,
        match="maturin develop --release --locked -m fluctara-rs/crates/fluctara-python/Cargo.toml",
    ):
        preflight_studio_export_runtime(find_spec_fn=lambda _name: None)

    stale_engine = types.ModuleType("fluctara_engine")
    stale_engine.__dict__["RustStudioTonalStream"] = lambda: None
    with pytest.raises(
        RuntimeError,
        match="maturin develop --release --locked -m fluctara-rs/crates/fluctara-python/Cargo.toml",
    ):
        preflight_studio_export_runtime(
            find_spec_fn=lambda _name: object(),
            import_module_fn=lambda _name: stale_engine,
        )

    valid_engine = types.ModuleType("fluctara_engine")
    valid_engine.__dict__["RustStudioTonalStream"] = lambda: None
    valid_engine.__dict__["RustStudioNoiseStream"] = lambda: None

    monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "true")
    with pytest.raises(RuntimeError, match="missing: ffmpeg, prlimit, ffprobe"):
        preflight_studio_export_runtime(
            find_spec_fn=lambda _name: object(),
            import_module_fn=lambda _name: valid_engine,
            which_fn=lambda tool: (
                None if tool in {"ffmpeg", "prlimit", "ffprobe"} else f"/usr/bin/{tool}"
            ),
        )

    monkeypatch.delenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", raising=False)
    preflight_studio_export_runtime(
        find_spec_fn=lambda _name: object(),
        import_module_fn=lambda _name: valid_engine,
        which_fn=lambda tool: f"/usr/bin/{tool}",
    )


def test_allocate_private_scratch_dir_sets_0700_and_cleans_up_on_failure(
    tmp_path: Path,
) -> None:
    """Fallback parent and per-run directory are 0700, and failed setup leaves nothing."""
    parent = tmp_path / "output" / "e2e-runtime"
    observed_run_dir: Path | None = None
    with (
        pytest.raises(RuntimeError, match="simulated setup failure"),
        allocate_private_scratch_dir(parent) as run_dir,
    ):
        observed_run_dir = run_dir
        assert (parent.stat().st_mode & 0o777) == 0o700
        assert (run_dir.stat().st_mode & 0o777) == 0o700
        (run_dir / "billing_state.db").write_bytes(b"disposable")
        raise RuntimeError("simulated setup failure")

    assert observed_run_dir is not None
    assert not observed_run_dir.exists()

    with allocate_private_scratch_dir(parent) as reused_parent_run_dir:
        assert (reused_parent_run_dir.stat().st_mode & 0o777) == 0o700
    assert not reused_parent_run_dir.exists()

    with allocate_private_scratch_dir(None) as default_dir:
        assert (default_dir.stat().st_mode & 0o777) == 0o700
    assert not default_dir.exists()


def _refuse_preflight() -> None:
    raise AssertionError("preflight must not run while Studio exports are disabled")


def test_choose_scratch_parent_uses_the_system_default_without_exports(tmp_path: Path) -> None:
    """Disabled exports neither preflight nor read mounts; the system temp directory serves."""
    assert (
        choose_scratch_parent(
            state=tmp_path / "state.json",
            repo_root=tmp_path,
            environ={"FLUCTARA_STUDIO_EXPORTS_ENABLED": "false"},
            preflight=_refuse_preflight,
            mountinfo_reader=lambda: pytest.fail("mount table must not be read"),
        )
        is None
    )


def test_choose_scratch_parent_checks_export_root_then_candidates_in_order(tmp_path: Path) -> None:
    """Enabled exports preflight once, validate the export root, then try the three parents."""
    calls: list[tuple[tuple[Path, ...], str]] = []
    preflights: list[str] = []

    def record(candidates: Sequence[Path], *, mountinfo: str) -> Path:
        calls.append((tuple(candidates), mountinfo))
        return candidates[0]

    chosen = choose_scratch_parent(
        state=tmp_path / "state" / "login.json",
        repo_root=tmp_path / "repo",
        environ={
            "FLUCTARA_STUDIO_EXPORTS_ENABLED": "true",
            "FLUCTARA_STUDIO_EXPORT_ROOT": "/media/exports/working",
        },
        preflight=lambda: preflights.append("checked"),
        mountinfo_reader=lambda: FIXTURE_MOUNTINFO,
        select=record,
    )
    system_temp = Path(tempfile.gettempdir()).resolve()
    assert preflights == ["checked"]
    assert calls == [
        ((Path("/media/exports/working"),), FIXTURE_MOUNTINFO),
        (
            (system_temp, tmp_path / "state", tmp_path / "repo" / "output" / "e2e-runtime"),
            FIXTURE_MOUNTINFO,
        ),
    ]
    assert chosen == system_temp


def test_choose_scratch_parent_without_export_root_selects_once(tmp_path: Path) -> None:
    """Without a configured export root only the scratch candidates are checked."""
    calls: list[tuple[Path, ...]] = []

    def record(candidates: Sequence[Path], *, mountinfo: str) -> Path:
        calls.append(tuple(candidates))
        return candidates[-1]

    chosen = choose_scratch_parent(
        state=tmp_path / "login.json",
        repo_root=tmp_path,
        environ={"FLUCTARA_STUDIO_EXPORTS_ENABLED": "true"},
        preflight=lambda: None,
        mountinfo_reader=lambda: FIXTURE_MOUNTINFO,
        select=record,
    )
    assert len(calls) == 1
    assert chosen == tmp_path / "output" / "e2e-runtime"


def test_choose_scratch_parent_refuses_a_volatile_export_root(tmp_path: Path) -> None:
    """A tmpfs export root is refused before any scratch directory is chosen."""
    devices = {Path("/"): _fake_stat(8, 5), Path("/volatile"): _fake_stat(0, 42)}
    with pytest.raises(RuntimeError, match="persistent non-root filesystem"):
        choose_scratch_parent(
            state=tmp_path / "login.json",
            repo_root=tmp_path,
            environ={
                "FLUCTARA_STUDIO_EXPORTS_ENABLED": "true",
                "FLUCTARA_STUDIO_EXPORT_ROOT": "/volatile/exports",
            },
            preflight=lambda: None,
            mountinfo_reader=lambda: FIXTURE_MOUNTINFO,
            select=lambda candidates, *, mountinfo: select_durable_scratch_parent(
                candidates,
                mountinfo=mountinfo,
                stat_fn=lambda path: devices[path],
                exists_fn=lambda path: path in devices,
                is_symlink_fn=lambda _path: False,
            ),
        )


def test_read_mountinfo_returns_the_live_mount_table() -> None:
    """The reader returns this process's mount table, which always mounts the root."""
    assert any(line.split()[4] == "/" for line in read_mountinfo().splitlines())
