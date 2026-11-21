# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio export storage durability rule
"""Prove the one durability rule the export runtime and its test harnesses share."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from fluctara.studio.export_runtime import (
    DURABLE_FILESYSTEMS,
    MOUNTINFO_LIMIT,
    durable_device_ids,
    on_durable_storage,
    read_mountinfo,
)

MOUNTINFO = "\n".join(
    (
        "28 1 8:5 / / rw,relatime shared:1 - ext4 /dev/sda5 rw",
        "29 28 0:42 / /tmp rw,nosuid,nodev shared:2 - tmpfs tmpfs rw",
        "30 28 8:17 / /srv rw,relatime shared:3 - xfs /dev/sdb1 rw",
        "31 28 0:5 / /proc rw,nosuid shared:4 - proc proc rw",
        "32 28 8:18",
    )
)
ROOT_DEVICE = os.makedev(8, 5)
DEVICES = {Path("/"): ROOT_DEVICE, Path("/tmp"): os.makedev(0, 42), Path("/srv"): os.makedev(8, 17)}


def _stat(path: Path) -> os.stat_result:
    """Return a stat result whose device is the recorded mount of ``path``."""
    return os.stat_result((0o040700, 1, DEVICES[path], 1, 0, 0, 4096, 0.0, 0.0, 0.0))


def _exists(path: Path) -> bool:
    """Only the recorded mount points exist."""
    return path in DEVICES


def test_durable_devices_are_the_persistent_filesystem_types_only() -> None:
    """Only persistent local filesystem types count; short lines add nothing; the bound refuses."""
    assert {"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs"} == DURABLE_FILESYSTEMS
    assert durable_device_ids(MOUNTINFO) == {"8:5", "8:17"}
    assert durable_device_ids("x" * MOUNTINFO_LIMIT) == frozenset()
    with pytest.raises(OSError, match="verification bound"):
        durable_device_ids("x" * (MOUNTINFO_LIMIT + 1))


def test_a_missing_directory_is_judged_by_where_it_would_be_created() -> None:
    """A path that does not exist yet takes the device of its nearest existing ancestor."""
    durable = durable_device_ids(MOUNTINFO)
    new = Path("/srv/fluctara/exports/new")
    volatile = Path("/tmp/fluctara/exports")
    assert on_durable_storage(new, durable, ROOT_DEVICE, stat=_stat, exists=_exists)
    assert not on_durable_storage(volatile, durable, ROOT_DEVICE, stat=_stat, exists=_exists)


def test_the_system_root_never_counts_although_its_filesystem_is_durable() -> None:
    """Storage on the root device refuses even though ext4 is a durable filesystem type."""
    durable = durable_device_ids(MOUNTINFO)
    assert "8:5" in durable
    assert not on_durable_storage(
        Path("/var/lib/fluctara"), durable, ROOT_DEVICE, stat=_stat, exists=_exists
    )


def test_the_walk_to_an_existing_ancestor_stops_at_the_root() -> None:
    """When no ancestor exists the walk ends at the root instead of looping."""
    visited: list[Path] = []

    def never(path: Path) -> bool:
        visited.append(path)
        return False

    durable = durable_device_ids(MOUNTINFO)
    assert not on_durable_storage(Path("/a/b"), durable, ROOT_DEVICE, stat=_stat, exists=never)
    assert visited == [Path("/a/b"), Path("/a"), Path("/")]


def test_the_live_rule_reads_the_kernel_mount_table_within_its_bound() -> None:
    """The live mount table is read within its bound and always mounts the root."""
    table = read_mountinfo()
    assert 0 < len(table) <= MOUNTINFO_LIMIT
    assert any(line.split()[4] == "/" for line in table.splitlines())
    assert on_durable_storage(Path("/"), frozenset(), Path("/").stat().st_dev) is False
