# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Inherited native worker lifetime qualification
"""Observe actual kernel locks across owned processes without replacing OS primitives."""

import select
import subprocess
import sys
from pathlib import Path

import pytest

from fluctara.billing.resource_workers import (
    ResourceWorkersBusy,
    inheritable_resource_worker_guard,
    resource_worker_guard,
    verify_inherited_resource_guard,
)


def test_worker_child_keeps_exclusive_lease_after_parent_descriptor_closes(tmp_path: Path) -> None:
    """An owned child prevents redispatch until its actual process lifetime ends."""
    path = str(tmp_path / "billing.db")
    with inheritable_resource_worker_guard(path, exclusive=True) as guard:
        child = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-c",
                """
import sys
from fluctara.billing.resource_workers import verify_inherited_resource_guard
identity=verify_inherited_resource_guard(sys.argv[1],int(sys.argv[2]),exclusive=True)
print(identity,flush=True)
input()
""",
                path,
                str(guard.descriptor),
            ],
            pass_fds=(guard.descriptor,),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert child.stdout is not None
            ready, _, _ = select.select([child.stdout], [], [], 15)
            assert ready and child.stdout.readline().strip() == guard.identity
        except BaseException:
            child.kill()
            child.communicate(timeout=120)
            raise
    try:
        with (
            pytest.raises(ResourceWorkersBusy, match="active"),
            resource_worker_guard(path, exclusive=True),
        ):
            pytest.fail("A live inherited worker was treated as abandoned")
        assert child.poll() is None
    finally:
        child.kill()
        child.communicate(timeout=120)
    with resource_worker_guard(path, exclusive=True) as recovered:
        assert recovered == guard.identity


def test_changed_named_inode_refuses_inherited_descriptor(tmp_path: Path) -> None:
    """Replacing a guard name never transfers the old worker's persisted identity."""
    path = str(tmp_path / "billing.db")
    with inheritable_resource_worker_guard(path, exclusive=True) as guard:
        original = Path(path + ".resource-workers.lock")
        original.rename(tmp_path / "preserved-original-guard")
        original.touch()
        with pytest.raises(ResourceWorkersBusy, match="identity changed"):
            verify_inherited_resource_guard(path, guard.descriptor, exclusive=True)


def test_volatile_or_invalid_custody_cannot_be_inherited() -> None:
    """A subprocess cannot claim persistent fencing from memory or an ambiguous descriptor."""
    with (
        pytest.raises(ResourceWorkersBusy, match="Volatile"),
        inheritable_resource_worker_guard(":memory:"),
    ):
        pytest.fail("Volatile storage supplied a persistent worker lease")
    for path, descriptor in ((":memory:", 1), ("billing.db", -1), ("billing.db", True)):
        with pytest.raises(ResourceWorkersBusy, match="Invalid"):
            verify_inherited_resource_guard(path, descriptor)
