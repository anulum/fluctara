# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production update script tests
"""Tests for ``deploy/rollback.sh``: back to the release before the current one.

Each test first releases on the disposable host of ``test_deploy_update_script`` with the
real ``deploy/update.sh``, so the rollback finds what a release really leaves behind.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tests.integration.test_deploy_python_move import EARLIER_PATCH, MoveHarness
from tests.integration.test_deploy_update_script import (
    NEW_SHA,
    OLD_SHA,
    REPO_ROOT,
    UpdateHarness,
    _write_stub,
)

# A release with one migration more than the deployed one.
MIGRATION: dict[str, str | None] = {
    "src/fluctara/db/migrations/versions/b2_second.py": "# second\n"
}
ROLES = (
    "app",
    "auth",
    "billing",
    "mail",
    "rights",
    "delivery",
    "evidence-graph",
    "claim-lifecycle",
)


def _roll_back(
    harness: UpdateHarness, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the rollback script of the release on disk; the log holds only its calls."""
    harness.call_log.write_text("")
    env = os.environ.copy()
    env["PATH"] = f"{harness.stub_bin}:{env['PATH']}"
    env.update(
        {
            "FLUCTARA_APP_DIR": str(harness.app_dir),
            "FLUCTARA_APP_HOME": str(harness.app_home),
            "FLUCTARA_ENV_FILE": str(harness.env_file),
            "FLUCTARA_BACKUP_BASE": str(harness.tmp / "backups"),
            "FLUCTARA_HEALTH_TIMEOUT": "4",
            "FLUCTARA_JOB_TIMEOUT": "4",
            "FLUCTARA_SYSTEMD_DIR": str(harness.systemd_dir),
            "FLUCTARA_TEST_TIMERS": "fluctara-mail-deliver.timer",
            **(extra_env or {}),
        }
    )
    return subprocess.run(
        ["bash", str(harness.app_dir / "deploy" / "rollback.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=harness.timeout,
    )


def _released(harness: UpdateHarness, extra_env: dict[str, str] | None = None) -> UpdateHarness:
    """Release on the harness and return it."""
    result = harness.run(extra_env)
    assert result.returncode == 0, result.stderr
    return harness


def test_a_moved_host_returns_to_its_old_environment(tmp_path: Path) -> None:
    """Tree, link and record are those of the old release; nothing is installed or built."""
    harness = MoveHarness(tmp_path)
    moved = harness.move()
    assert moved.returncode == 0, moved.stderr

    result = _roll_back(harness)

    assert result.returncode == 0, result.stderr
    assert harness.link.readlink() == Path(harness.old_environment.name)
    assert (harness.app_dir / "README.md").read_text() == "base\n"
    assert harness.deployed_sha() == OLD_SHA
    assert harness.new_environment.is_dir()
    assert "pip" not in harness.calls
    assert "maturin" not in harness.calls
    order = [
        harness.position("systemctl stop fluctara-mail-deliver.timer"),
        harness.calls.splitlines().index("systemctl stop fluctara"),
        harness.position("fluctara ops sqlite-backup --reason prerollback"),
        harness.position("systemctl daemon-reload"),
        harness.position("systemctl restart fluctara"),
        harness.position("systemctl start fluctara-mail-deliver.timer"),
    ]
    assert order == sorted(order)
    assert "Service was stopped for" in result.stdout
    assert "Timer still stopped: fluctara-user-statistics.timer" in result.stdout
    assert "Timer still stopped: fluctara-mail-deliver.timer" not in result.stdout


def test_a_linked_environment_becomes_the_way_back(tmp_path: Path) -> None:
    """An environment named after its series, as earlier moves wrote it, is found again."""
    harness = MoveHarness(tmp_path)
    harness.name_environment(".venv-3.14")
    moved = harness.move(EARLIER_PATCH)
    assert moved.returncode == 0, moved.stderr

    result = _roll_back(harness)

    assert result.returncode == 0, result.stderr
    assert harness.link.readlink() == Path(".venv-3.14")
    assert harness.deployed_sha() == OLD_SHA


@pytest.mark.parametrize("rust_changed", [False, True])
def test_a_release_on_the_same_python_is_installed_back(tmp_path: Path, rust_changed: bool) -> None:
    """The shared environment gets the old packages, and the old extension if it differs."""
    release: dict[str, str | None] = {"README.md": "release\n"}
    if rust_changed:
        release["fluctara-rs/src/lib.rs"] = "// changed\n"
    harness = _released(UpdateHarness(tmp_path, release))

    result = _roll_back(harness)

    assert result.returncode == 0, result.stderr
    assert (harness.app_dir / "README.md").read_text() == "base\n"
    assert (harness.app_dir / "fluctara-rs" / "target" / "libengine.so").exists()
    assert harness.deployed_sha() == OLD_SHA
    assert "pip install --require-hashes" in harness.calls
    assert "pip install --no-deps -e ." in harness.calls
    assert ("maturin develop" in harness.calls) is rust_changed


def test_different_migrations_need_a_decision(tmp_path: Path) -> None:
    """The script does not guess whether the databases go back as well."""
    harness = _released(UpdateHarness(tmp_path, MIGRATION))

    refused = _roll_back(harness)

    assert refused.returncode != 0
    assert "Set FLUCTARA_RESTORE_BACKUP or FLUCTARA_KEEP_DATABASES=1." in refused.stderr
    assert "> b2_second.py" in refused.stdout
    assert harness.calls == ""
    assert harness.deployed_sha() == NEW_SHA

    kept = _roll_back(harness, {"FLUCTARA_KEEP_DATABASES": "1"})

    assert kept.returncode == 0, kept.stderr
    assert "sqlite-restore" not in harness.calls
    assert harness.deployed_sha() == OLD_SHA


def test_reworded_migrations_need_no_decision(tmp_path: Path) -> None:
    """The databases are the same when the releases have the same list of migrations."""
    changed: dict[str, str | None] = {
        "src/fluctara/db/migrations/versions/a1_first.py": "# first, reworded\n"
    }
    harness = _released(UpdateHarness(tmp_path, changed))

    result = _roll_back(harness)

    assert result.returncode == 0, result.stderr
    assert harness.deployed_sha() == OLD_SHA


def _write_markers(harness: UpdateHarness, value: int, names: tuple[str, ...]) -> None:
    """Store one value in every named database."""
    (harness.tmp / "db").mkdir(exist_ok=True)
    for name in names:
        with contextlib.closing(sqlite3.connect(harness.tmp / "db" / f"{name}.db")) as store:
            store.execute("CREATE TABLE IF NOT EXISTS marker (value INTEGER)")
            store.execute("DELETE FROM marker")
            store.execute("INSERT INTO marker VALUES (?)", (value,))
            store.commit()


def _read_markers(databases: list[Path]) -> set[int]:
    """The values that the databases hold."""
    values = set()
    for path in databases:
        with contextlib.closing(sqlite3.connect(path)) as store:
            values.add(int(store.execute("SELECT value FROM marker").fetchone()[0]))
    return values


def test_the_databases_return_to_the_restore_point(tmp_path: Path) -> None:
    """The real commands restore all stores of the set and first save what was written since."""
    harness = UpdateHarness(tmp_path, MIGRATION)
    harness.timeout = 240
    _write_stub(
        harness.venv_bin / "fluctara",
        f'echo "fluctara $*" >> "{harness.call_log}"\n'
        '[[ "$2" == sqlite-safety-gate ]] && exit 0\n'
        f"PYTHONPATH={REPO_ROOT / 'src'} exec {sys.executable} -c "
        "'import sys; from fluctara.cli import main; sys.exit(main())' \"$@\"\n",
    )
    names = (*ROLES, "outcomes")
    _write_markers(harness, 1, names)
    _released(harness)
    _write_markers(harness, 2, names)
    (restore_point,) = (tmp_path / "backups" / "predeploy").iterdir()

    result = _roll_back(harness, {"FLUCTARA_RESTORE_BACKUP": str(restore_point)})

    assert result.returncode == 0, result.stderr
    assert _read_markers([tmp_path / "db" / f"{name}.db" for name in names]) == {1}
    (saved,) = (tmp_path / "backups" / "prerollback").iterdir()
    entries = json.loads((saved / "manifest.json").read_text())["entries"]
    assert {entry["role"] for entry in entries} == set(names)
    assert _read_markers([saved / Path(entry["backup_path"]).name for entry in entries]) == {2}
    lines = harness.calls.splitlines()
    verified = next(i for i, line in enumerate(lines) if "sqlite-verify-backup" in line)
    assert verified < lines.index("systemctl stop fluctara")


def test_a_damaged_restore_point_leaves_the_service_running(tmp_path: Path) -> None:
    """The set is verified before anything stops."""
    harness = _released(UpdateHarness(tmp_path, MIGRATION))

    result = _roll_back(
        harness,
        {
            "FLUCTARA_RESTORE_BACKUP": str(tmp_path / "backups" / "damaged"),
            "FLUCTARA_TEST_FAIL": "fluctara ops sqlite-verify-backup",
        },
    )

    assert result.returncode != 0
    assert "systemctl" not in harness.calls
    assert harness.deployed_sha() == NEW_SHA


def test_a_failure_after_the_stop_says_what_is_down(tmp_path: Path) -> None:
    """The message names the rollback, the timer and the backup of the present state."""
    harness = _released(UpdateHarness(tmp_path, {"README.md": "release\n"}))

    result = _roll_back(
        harness, {"FLUCTARA_TEST_FAIL": "fluctara ops sqlite-backup --reason prerollback"}
    )

    assert result.returncode != 0
    assert "The rollback failed after fluctara was stopped" in result.stderr
    assert f"Backup: {tmp_path}/backups/prerollback/" in result.stderr
    assert "systemctl restart" not in harness.calls
    assert (harness.app_dir / "README.md").read_text() == "release\n"


def test_without_a_complete_previous_release_nothing_happens(tmp_path: Path) -> None:
    """A copy without its record was interrupted, and one may never have been made."""
    harness = _released(UpdateHarness(tmp_path, {"README.md": "release\n"}))
    previous = tmp_path / "opt" / "app-previous"
    (previous / "DEPLOYED_SHA").unlink()

    result = _roll_back(harness)

    assert result.returncode != 0
    assert f"{previous} holds no complete release" in result.stderr
    assert harness.calls == ""


@pytest.mark.parametrize("name", [".venv-3.11", ".venv-3.14.0", "../elsewhere"])
def test_a_missing_environment_refuses(tmp_path: Path, name: str) -> None:
    """The old release cannot run without its environment, which must lie in the application."""
    harness = _released(UpdateHarness(tmp_path, {"README.md": "release\n"}))
    (tmp_path / "opt" / "app-previous" / ".environment").write_text(name + "\n")

    result = _roll_back(harness)

    assert result.returncode != 0
    assert f"{name}, the environment of release {OLD_SHA[:7]}, does not exist" in result.stderr
    assert harness.calls == ""


def test_only_a_release_that_answers_becomes_the_way_back(tmp_path: Path) -> None:
    """A release that does not answer never replaces the copy of the one before it."""
    harness = UpdateHarness(tmp_path, {"README.md": "release\n"})

    result = harness.run({"FLUCTARA_TEST_SERVED_RELEASE": NEW_SHA})

    assert result.returncode == 0, result.stderr
    assert f"fluctara does not report {OLD_SHA}" in result.stdout
    assert not (tmp_path / "opt" / "app-previous").exists()


def test_a_repeated_attempt_keeps_the_first_copy(tmp_path: Path) -> None:
    """The first attempt mixed new source into the application; the copy must not take it."""
    harness = UpdateHarness(tmp_path, {"README.md": "release\n"})
    failed = harness.run({"FLUCTARA_TEST_FAIL": "pip install --no-deps"})
    assert failed.returncode != 0
    assert (harness.app_dir / "README.md").read_text() == "release\n"

    _released(harness)

    previous = tmp_path / "opt" / "app-previous"
    assert (previous / "README.md").read_text() == "base\n"
    assert (previous / "DEPLOYED_SHA").read_text() == OLD_SHA + "\n"
