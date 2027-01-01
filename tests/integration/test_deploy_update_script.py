# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production update script tests
"""Hermetic tests for ``deploy/update.sh`` (apply a staged release tree on the host).

Runs the real script against a disposable application directory and a staged
release tree with its manifest, with stubbed system binaries (``runuser``,
``systemctl``, ``curl``) and a stubbed venv, so no root, network or real service
is involved. ``rsync`` is real: the content classification, the sync and the
protection of runtime-only paths are exercised as on the host.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
UPDATE_SH = REPO_ROOT / "deploy" / "update.sh"
# What the staged tree of a release brings for its own installation.
DEPLOY_FILES = (
    "consent_proof_units.sh",
    "env_file.sh",
    "host_steps.sh",
    "python_environment.sh",
    "requirements-uv.txt",
    "rollback.sh",
    "user_statistics_units.sh",
)

_VERSION = re.search(
    r'^PRODUCTION_PYTHON="(.+)"$',
    (REPO_ROOT / "deploy" / "python_environment.sh").read_text(),
    re.MULTILINE,
)
assert _VERSION is not None
#: The interpreter that a release names.
PRODUCTION_PYTHON = _VERSION[1]

OLD_SHA = "a" * 40
NEW_SHA = "b" * 40
BASE_TREE = {
    "pyproject.toml": "[project]\nname = 'fluctara'\nrequires-python = \">=3.14\"\n",
    "alembic.ini": "[alembic]\n",
    "README.md": "base\n",
    "fluctara-rs/src/lib.rs": "// base\n",
    "src/fluctara/db/migrations/env.py": "# base\n",
    "src/fluctara/db/migrations/versions/a1_first.py": "# first\n",
    "validation/scripts/smoke_test.py": "print('smoke')\n",
}


def _write_stub(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


def _write_tree(root: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    (root / "deploy").mkdir(exist_ok=True)
    for name in DEPLOY_FILES:
        shutil.copyfile(REPO_ROOT / "deploy" / name, root / "deploy" / name)


def manifest_of(root: Path) -> str:
    """Return the tree manifest exactly as release.sh and update.sh compute it."""
    result = subprocess.run(
        ["bash", "-c", "find . -type f -print0 | sort -z | xargs -0 -r sha256sum"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


class UpdateHarness:
    """Disposable host layout: a deployed tree, runtime paths and a staged release."""

    def __init__(self, tmp_path: Path, release: dict[str, str | None] | None = None) -> None:
        self.tmp = tmp_path
        self.timeout = 60
        self.call_log = tmp_path / "calls.log"
        self.call_log.write_text("")
        self.app_home = tmp_path / "home"
        self.app_home.mkdir()

        self.app_dir = tmp_path / "opt" / "app"
        _write_tree(self.app_dir, BASE_TREE)
        (self.app_dir / "DEPLOYED_SHA").write_text(OLD_SHA + "\n")
        (self.app_dir / "fluctara-rs" / "target").mkdir()
        (self.app_dir / "fluctara-rs" / "target" / "libengine.so").write_text("built\n")
        (self.app_dir / "src" / "fluctara" / "__pycache__").mkdir(parents=True)
        (self.app_dir / "src" / "fluctara" / "__pycache__" / "x.pyc").write_text("pyc\n")
        self.venv_bin = self.app_dir / ".venv" / "bin"
        self.venv_bin.mkdir(parents=True)
        self._seed_venv()

        tree = dict(BASE_TREE)
        for rel, content in (release or {}).items():
            if content is None:
                tree.pop(rel)
            else:
                tree[rel] = content
        self.systemd_dir = tmp_path / "etc" / "systemd" / "system"
        self.systemd_dir.mkdir(parents=True)
        self.staged = tmp_path / "releases" / NEW_SHA
        _write_tree(self.staged, tree)
        self.manifest = tmp_path / "releases" / f"{NEW_SHA}.sha256"
        self.manifest.write_text(manifest_of(self.staged))

        self.stub_bin = tmp_path / "bin"
        self.stub_bin.mkdir()
        self._seed_system_stubs()

        self.env_file = tmp_path / "fluctara.env"
        self.env_file.write_text(
            f"FLUCTARA_DB_PATH={tmp_path}/db/app.db\n"
            f"FLUCTARA_AUTH_DB_PATH={tmp_path}/db/auth.db\n"
            f"FLUCTARA_BILLING_DB_PATH={tmp_path}/db/billing.db\n"
            f"FLUCTARA_MAIL_DB_PATH={tmp_path}/db/mail.db\n"
            f"FLUCTARA_RIGHTS_DB_PATH={tmp_path}/db/rights.db\n"
            f"FLUCTARA_DELIVERY_DB_PATH={tmp_path}/db/delivery.db\n"
            f"FLUCTARA_EVIDENCE_GRAPH_DB_PATH={tmp_path}/db/evidence-graph.db\n"
            f"FLUCTARA_CLAIM_LIFECYCLE_DB_PATH={tmp_path}/db/claim-lifecycle.db\n"
            "FLUCTARA_TEST_SENTINEL=env-file-propagated\n"
            # systemd EnvironmentFiles hold credentials LITERALLY — $ ! ` * ~
            # must survive un-expanded (a real prod SMTP password aborted the
            # sourcing-based loader under set -u via its literal `$!`).
            "FLUCTARA_TEST_METACHAR=p?@ss~word*$!?`x`*\n"
            'FLUCTARA_TEST_QUOTED="quoted value"\n'
        )

    def _seed_venv(self) -> None:
        # activate must put the stub venv binaries on PATH, as a real venv does.
        (self.venv_bin / "activate").write_text(
            f'export VIRTUAL_ENV="{self.venv_bin.parent}"\nexport PATH="{self.venv_bin}:$PATH"\n'
        )
        logger = (
            f'echo "$(basename "$0") $* '
            f"SENTINEL=${{FLUCTARA_TEST_SENTINEL:-unset}} "
            f"METACHAR=${{FLUCTARA_TEST_METACHAR:-unset}} "
            f"QUOTED=${{FLUCTARA_TEST_QUOTED:-unset}} "
            f'HOME=$HOME JOBS=${{CARGO_BUILD_JOBS:-unset}}" >> "{self.call_log}"\n'
        )
        for name in ("pip", "fluctara", "maturin", "alembic"):
            _write_stub(
                self.venv_bin / name,
                logger
                + 'call="$(basename "$0") $*"\n'
                + '[[ -z "${FLUCTARA_TEST_FAIL:-}" || "$call" != "$FLUCTARA_TEST_FAIL"* ]]\n',
            )
        # The interpreter probe answers with FLUCTARA_TEST_VENV_PYTHON and is not logged.
        probe = (
            '[[ "$*" == *version_info* ]] && '
            f'{{ version="${{FLUCTARA_TEST_VENV_PYTHON-{PRODUCTION_PYTHON}}}"; '
            '[[ -n "$version" ]] || exit 1; echo "$version"; exit 0; }\n'
        )
        _write_stub(
            self.venv_bin / "python",
            probe
            + logger
            + '[[ "${FLUCTARA_TEST_FAIL_DRYRUN:-0}" == 1 && "$*" == *create_app* ]] && exit 3\n'
            + "exit 0\n",
        )

    def _seed_system_stubs(self) -> None:
        # runuser: drop "-u <user> --" and exec the payload as the same user.
        _write_stub(
            self.stub_bin / "runuser",
            'while [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"\n',
        )
        # install -d -o <user> -g <group> -m <mode> <dir>: ownership is the host's job.
        _write_stub(self.stub_bin / "install", 'mkdir -p "${@: -1}"\n')
        _write_stub(
            self.stub_bin / "systemctl",
            f'echo "systemctl $*" >> "{self.call_log}"\n'
            'case "$1 ${*: -1}" in\n'
            '  "is-active "*.timer) [[ " $FLUCTARA_TEST_TIMERS " == *" ${*: -1} "* ]] ;;\n'
            # A job reports "activating" as often as the test asks for, then "inactive".
            '  "show fluctara-mail-deliver.service")\n'
            f'    asked="$(grep -c "^systemctl show .*mail-deliver" "{self.call_log}")"\n'
            '    if [[ "$asked" -gt "${FLUCTARA_TEST_MAIL_JOB_POLLS:-0}" ]]; then\n'
            "      echo inactive; else echo activating; fi ;;\n"
            '  "show "*) echo inactive ;;\n'
            '  "stop fluctara") eval "${FLUCTARA_TEST_ON_STOP:-:}" ;;\n'
            "esac\n",
        )
        _write_stub(
            self.stub_bin / "curl",
            f'echo "curl $*" >> "{self.call_log}"\n'
            '[[ "${FLUCTARA_TEST_UNHEALTHY:-0}" == 1 ]] && exit 7\n'
            # Like the service, report the release recorded in the tree it started from.
            f'release="$(cat "{self.app_dir}/DEPLOYED_SHA" 2>/dev/null)"\n'
            'release="${FLUCTARA_TEST_SERVED_RELEASE:-$release}"\n'
            'printf \'{"status": "ok", "version": "9.9.9", "release": "%s"}\\n\' "$release"\n',
        )

    def run(self, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Run the real update.sh with the harness environment."""
        env = os.environ.copy()
        env["PATH"] = f"{self.stub_bin}:{env['PATH']}"
        env.update(
            {
                "FLUCTARA_APP_DIR": str(self.app_dir),
                "FLUCTARA_APP_HOME": str(self.app_home),
                "FLUCTARA_ENV_FILE": str(self.env_file),
                "FLUCTARA_BACKUP_BASE": str(self.tmp / "backups"),
                "FLUCTARA_STAGING_BASE": str(self.tmp / "staging"),
                "FLUCTARA_HEALTH_TIMEOUT": "4",
                "FLUCTARA_JOB_TIMEOUT": "4",
                "FLUCTARA_TEST_TIMERS": "fluctara-mail-deliver.timer",
                "FLUCTARA_RELEASE_SHA": NEW_SHA,
                "FLUCTARA_STAGED_TREE": str(self.staged),
                "FLUCTARA_SYSTEMD_DIR": str(self.systemd_dir),
            }
        )
        env.update(extra_env or {})
        return subprocess.run(
            ["bash", str(UPDATE_SH)], env=env, capture_output=True, text=True, timeout=self.timeout
        )

    @property
    def calls(self) -> str:
        """Every stubbed command the run invoked, one per line."""
        return self.call_log.read_text()

    def deployed_sha(self) -> str:
        """The release the application directory records."""
        return (self.app_dir / "DEPLOYED_SHA").read_text().strip()


def test_docs_change_syncs_tree_and_skips_rust_and_migrations(tmp_path: Path) -> None:
    """A documentation release syncs, backs up eight databases and restarts without builds."""
    harness = UpdateHarness(tmp_path, {"README.md": "docs only\n"})

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert (harness.app_dir / "README.md").read_text() == "docs only\n"
    assert harness.deployed_sha() == NEW_SHA
    # An existing host receives the daily statistics units from the release itself.
    timer = (harness.systemd_dir / "fluctara-user-statistics.timer").read_text()
    assert "OnCalendar=*-*-* 00:15:00 UTC" in timer
    service = (harness.systemd_dir / "fluctara-user-statistics.service").read_text()
    assert "fluctara ops user-statistics-snapshot" in service
    assert f"ReadWritePaths={harness.tmp / 'db'}" in service
    assert "systemctl enable --now fluctara-user-statistics.timer" in harness.calls
    timer_enabled = harness.calls.index("fluctara-user-statistics.timer")
    assert timer_enabled < harness.calls.index("systemctl restart")
    # The consent-proof retention sweep arrives the same way (RET-CONSENT-PROOF).
    sweep = (harness.systemd_dir / "fluctara-consent-proof-retention.service").read_text()
    assert "fluctara ops consent-proof-retention" in sweep
    assert f"ReadWritePaths={harness.tmp / 'db'}" in sweep
    sweep_enabled = harness.calls.index("fluctara-consent-proof-retention.timer")
    assert sweep_enabled < harness.calls.index("systemctl restart")
    calls = harness.calls
    assert "fluctara ops sqlite-backup" in calls
    for name in ("auth", "billing", "mail", "rights", "delivery", "evidence-graph"):
        assert f"--database {name}=" in calls
    assert "--database claim-lifecycle=" in calls
    assert "--database app=" in calls
    # The four stores that the service creates on first use exist before the first backup.
    created = calls.splitlines()[0]
    assert created.startswith("python -c import sqlite3")
    for name in ("rights", "delivery", "evidence-graph", "claim-lifecycle"):
        assert f"{harness.tmp}/db/{name}.db" in created
    lock = "pip install --require-hashes -r docs/trust/sbom/requirements-runtime-py3.14.txt --quiet"
    assert lock in calls
    assert "pip install --no-deps -e . --quiet" in calls
    assert calls.index(lock) < calls.index("pip install --no-deps -e .")
    assert ".[all]" not in calls
    assert "maturin" not in calls
    assert "sqlite-safety-gate" not in calls
    assert "alembic" not in calls
    assert "systemctl restart fluctara" in calls
    assert "curl -fsS http://127.0.0.1:8000/ready" in calls
    assert "1 changed path(s)" in result.stdout
    assert "Rust source unchanged" in result.stdout
    assert "Migrations unchanged" in result.stdout
    assert f"Deployed: {NEW_SHA}" in result.stdout
    assert not harness.staged.exists()
    assert not harness.manifest.exists()


def test_runtime_paths_survive_and_deleted_files_go(tmp_path: Path) -> None:
    """The sync removes files the release dropped and never touches runtime-only paths."""
    harness = UpdateHarness(tmp_path, {"validation/scripts/smoke_test.py": None})

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert not (harness.app_dir / "validation" / "scripts" / "smoke_test.py").exists()
    assert (harness.app_dir / ".venv" / "bin" / "pip").exists()
    assert (harness.app_dir / "fluctara-rs" / "target" / "libengine.so").read_text() == "built\n"
    assert (harness.app_dir / "src" / "fluctara" / "__pycache__" / "x.pyc").exists()
    # The file and its two emptied directories.
    assert "3 changed path(s)" in result.stdout


def test_rust_and_migration_change_runs_full_path(tmp_path: Path) -> None:
    """Rust and migration changes rebuild the extension and rehearse before migrating."""
    harness = UpdateHarness(
        tmp_path,
        {
            "fluctara-rs/src/lib.rs": "// changed\n",
            "src/fluctara/db/migrations/env.py": "# changed\n",
        },
    )

    result = harness.run()

    assert result.returncode == 0, result.stderr
    calls = harness.calls
    assert "maturin develop --release -m crates/fluctara-python/Cargo.toml" in calls
    assert f"HOME={harness.app_home} JOBS=2" in calls
    assert "fluctara ops sqlite-safety-gate --reason premigration" in calls
    assert "--database claim-lifecycle=" in calls
    assert "alembic upgrade head" in calls
    assert calls.index("sqlite-backup") < calls.index("maturin") < calls.index("alembic")
    assert calls.index("alembic") < calls.index("systemctl restart")
    assert "2 changed path(s)" in result.stdout


MIGRATION: dict[str, str | None] = {"src/fluctara/db/migrations/env.py": "# changed\n"}


def _positions(calls: str, *expected: str) -> list[int]:
    """Line number of the first call that starts with each text; a missing one fails."""
    lines = calls.splitlines()
    return [next(i for i, line in enumerate(lines) if line.startswith(text)) for text in expected]


def test_the_restore_point_is_taken_while_nothing_writes(tmp_path: Path) -> None:
    """Preparation runs beside the service; backup and migration run after it has stopped."""
    harness = UpdateHarness(tmp_path, {**MIGRATION, "fluctara-rs/src/lib.rs": "// changed\n"})

    result = harness.run()

    assert result.returncode == 0, result.stderr
    order = _positions(
        harness.calls,
        "fluctara ops sqlite-backup --reason trial",
        "pip install --no-deps",
        "maturin develop",
        "fluctara ops sqlite-safety-gate",
        "python -c from fluctara.server import create_app",
        "systemctl stop fluctara-mail-deliver.timer",
        "systemctl show --property=ActiveState --value fluctara-mail-deliver.service",
        "systemctl stop fluctara",
        "fluctara ops sqlite-backup --reason predeploy",
        "alembic upgrade head",
        "systemctl restart fluctara",
        "curl -fsS",
        "systemctl start fluctara-mail-deliver.timer",
    )
    lines = harness.calls.splitlines()
    # The two stop lines share their beginning, so the service is looked up exactly; the running
    # release is asked for its readiness before the new one is.
    order[7] = lines.index("systemctl stop fluctara")
    order[11] = [i for i, line in enumerate(lines) if line.startswith("curl -fsS")][-1]
    assert order == sorted(order)
    assert "Service was stopped for" in result.stdout


def test_a_running_mail_job_may_finish_first(tmp_path: Path) -> None:
    """The service stops only after the job has ended, so no message is cut off or sent twice."""
    harness = UpdateHarness(tmp_path)

    result = harness.run({"FLUCTARA_TEST_MAIL_JOB_POLLS": "2"})

    assert result.returncode == 0, result.stderr
    lines = harness.calls.splitlines()
    polls = [i for i, line in enumerate(lines) if line.endswith("fluctara-mail-deliver.service")]
    assert len(polls) == 3
    assert polls[-1] < lines.index("systemctl stop fluctara")


def test_a_job_that_does_not_end_leaves_the_service_running(tmp_path: Path) -> None:
    """The release gives up, starts the timer again and never stops the service."""
    harness = UpdateHarness(tmp_path, MIGRATION)

    result = harness.run({"FLUCTARA_TEST_MAIL_JOB_POLLS": "99", "FLUCTARA_JOB_TIMEOUT": "1"})

    assert result.returncode != 0
    assert "fluctara-mail-deliver.service is still activating after 1s" in result.stderr
    lines = harness.calls.splitlines()
    assert lines[-1] == "systemctl start fluctara-mail-deliver.timer"
    assert "systemctl stop fluctara" not in lines
    assert "--reason predeploy" not in harness.calls
    assert not [line for line in lines if line.startswith("alembic")]
    assert harness.deployed_sha() == OLD_SHA


def test_a_stopped_timer_stays_stopped(tmp_path: Path) -> None:
    """A timer the operator had stopped before the release is not started by it."""
    harness = UpdateHarness(tmp_path)

    result = harness.run({"FLUCTARA_TEST_TIMERS": ""})

    assert result.returncode == 0, result.stderr
    assert "systemctl start" not in harness.calls
    assert "systemctl stop fluctara\n" in harness.calls


def test_a_failed_trial_backup_changes_nothing(tmp_path: Path) -> None:
    """A backup that cannot be made stops the release while the service still runs."""
    harness = UpdateHarness(tmp_path, {"README.md": "docs only\n"})

    result = harness.run({"FLUCTARA_TEST_FAIL": "fluctara ops sqlite-backup --reason trial"})

    assert result.returncode != 0
    assert "systemctl" not in harness.calls
    assert (harness.app_dir / "README.md").read_text() == "base\n"
    assert harness.deployed_sha() == OLD_SHA


@pytest.mark.parametrize(
    "step", ["fluctara ops sqlite-backup --reason predeploy", "alembic upgrade head"]
)
def test_a_failure_after_the_stop_says_what_is_down(tmp_path: Path, step: str) -> None:
    """The new release does not start, and the message names the timer and the backup."""
    harness = UpdateHarness(tmp_path, MIGRATION)

    result = harness.run({"FLUCTARA_TEST_FAIL": step})

    assert result.returncode != 0
    assert "failed after fluctara was stopped" in result.stderr
    assert "Timers still stopped: fluctara-mail-deliver.timer. Backup: " in result.stderr
    assert "systemctl restart" not in harness.calls
    assert harness.deployed_sha() == OLD_SHA
    assert harness.staged.exists()


WRITER = """
import signal, sqlite3, sys, time
stopped = []
signal.signal(signal.SIGTERM, lambda *_: stopped.append(1))
stores = [sqlite3.connect(path, isolation_level=None) for path in sys.argv[1:]]
for store in stores:
    store.execute("PRAGMA journal_mode=WAL")
    store.execute("PRAGMA synchronous=OFF")
    # One statement: a reader that sees the table finds its row too.
    store.execute("CREATE TABLE marker AS SELECT 0 AS value")
value = 0
while not stopped:
    value += 1
    for store in stores:
        store.execute("UPDATE marker SET value = ?", (value,))
    time.sleep(0.005)
"""


def _tables(path: Path) -> int:
    """Count the tables of one store."""
    with contextlib.closing(sqlite3.connect(path)) as store:
        return int(store.execute("SELECT count(*) FROM sqlite_master").fetchone()[0])


def _markers(paths: list[Path]) -> list[int]:
    """Read the marker of every store."""
    values = []
    for path in paths:
        with contextlib.closing(sqlite3.connect(path)) as store:
            values.append(store.execute("SELECT value FROM marker").fetchone()[0])
    return values


def test_every_store_of_the_restore_point_holds_one_moment(tmp_path: Path) -> None:
    """The real backup command runs beside a process that writes to all stores in turn.

    The service has created one of its three optional stores, so the set has nine.
    """
    harness = UpdateHarness(tmp_path)
    # Two sets of nine files reach the disk; a busy disk needs seconds for each.
    harness.timeout = 240
    _write_stub(
        harness.venv_bin / "fluctara",
        f"PYTHONPATH={REPO_ROOT / 'src'} exec {sys.executable} -c "
        "'import sys; from fluctara.cli import main; sys.exit(main())' \"$@\"\n",
    )
    names = [
        "app",
        "auth",
        "billing",
        "mail",
        "rights",
        "delivery",
        "evidence-graph",
        "claim-lifecycle",
        "outcomes",
    ]
    live = [tmp_path / "db" / f"{name}.db" for name in names]
    live[0].parent.mkdir()
    writer = subprocess.Popen([sys.executable, "-c", WRITER, *map(str, live)])
    try:
        deadline = time.monotonic() + 300
        while not live[-1].exists() or _tables(live[-1]) == 0 or min(_markers(live)) < 1:
            assert writer.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)
        # As systemd does, stopping the service signals the process and waits for its end.
        stop = f"kill -TERM {writer.pid}; while [ -d /proc/{writer.pid}/fd ] && "
        stop += f'[ -n "$(ls /proc/{writer.pid}/fd 2>/dev/null)" ]; do sleep 0.1; done'
        result = harness.run({"FLUCTARA_TEST_ON_STOP": stop})
    finally:
        writer.terminate()
        writer.wait(timeout=300)

    assert result.returncode == 0, result.stderr
    (restore_point,) = (tmp_path / "backups" / "predeploy").iterdir()
    manifest = json.loads((restore_point / "manifest.json").read_text())
    saved = _markers(
        [restore_point / Path(entry["backup_path"]).name for entry in manifest["entries"]]
    )
    assert {entry["role"] for entry in manifest["entries"]} == set(names)
    assert len(saved) == 9
    assert set(saved) == set(_markers(live))
    assert len(set(saved)) == 1
    assert not list((tmp_path / "backups" / "trial").iterdir())


def test_removed_rust_source_still_rebuilds(tmp_path: Path) -> None:
    """A deletion inside the Rust tree counts as a Rust change."""
    harness = UpdateHarness(tmp_path, {"fluctara-rs/src/lib.rs": None})

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert "maturin develop" in harness.calls


def test_identical_release_reapplies_without_builds(tmp_path: Path) -> None:
    """Re-applying the deployed tree changes no file and still restarts cleanly."""
    harness = UpdateHarness(tmp_path)

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert "0 changed path(s)" in result.stdout
    assert "maturin" not in harness.calls
    assert "systemctl restart fluctara" in harness.calls


def test_force_flags_override_skips(tmp_path: Path) -> None:
    """The force flags rebuild and migrate even when nothing in those trees moved."""
    harness = UpdateHarness(tmp_path, {"README.md": "docs only\n"})

    result = harness.run({"FLUCTARA_FORCE_RUST": "1", "FLUCTARA_FORCE_MIGRATE": "1"})

    assert result.returncode == 0, result.stderr
    assert "maturin develop" in harness.calls
    assert "alembic upgrade head" in harness.calls


def test_missing_release_sha_refuses_before_backup(tmp_path: Path) -> None:
    """Without a full commit ID nothing runs."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})
    result = harness.run({"FLUCTARA_RELEASE_SHA": ""})
    assert result.returncode != 0
    assert "FLUCTARA_RELEASE_SHA must be" in result.stderr
    assert harness.calls == ""
    assert harness.deployed_sha() == OLD_SHA


def test_missing_staged_tree_refuses_before_backup(tmp_path: Path) -> None:
    """A release needs its staged directory."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})
    result = harness.run({"FLUCTARA_STAGED_TREE": str(tmp_path / "absent")})
    assert result.returncode != 0
    assert "FLUCTARA_STAGED_TREE must name" in result.stderr
    assert harness.calls == ""


def test_staged_tree_of_another_release_refuses(tmp_path: Path) -> None:
    """The staged directory must be the one named after the selected commit."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})
    result = harness.run({"FLUCTARA_RELEASE_SHA": "c" * 40})
    assert result.returncode != 0
    assert "not named after FLUCTARA_RELEASE_SHA" in result.stderr
    assert harness.calls == ""


def test_tampered_staged_tree_refuses_before_backup(tmp_path: Path) -> None:
    """A staged file that no longer matches the manifest stops the release untouched."""
    harness = UpdateHarness(tmp_path, {"README.md": "reviewed\n"})
    (harness.staged / "README.md").write_text("altered after staging\n")

    result = harness.run()

    assert result.returncode != 0
    assert "differs from its manifest" in result.stderr
    assert harness.calls == ""
    assert (harness.app_dir / "README.md").read_text() == "base\n"
    assert harness.deployed_sha() == OLD_SHA


def test_a_venv_on_another_python_refuses_before_anything_changes(tmp_path: Path) -> None:
    """A release for another interpreter stops before backup, sync or install."""
    harness = UpdateHarness(tmp_path, {"README.md": "reviewed\n"})

    result = harness.run({"FLUCTARA_TEST_VENV_PYTHON": "3.12.13"})

    assert result.returncode != 0
    assert "requires Python 3.14, but" in result.stderr
    assert "runs Python 3.12.13." in result.stderr
    assert f"FLUCTARA_MOVE_PYTHON=1 moves the host to Python {PRODUCTION_PYTHON}" in result.stderr
    assert harness.calls == ""
    assert (harness.app_dir / "README.md").read_text() == "base\n"
    assert harness.deployed_sha() == OLD_SHA


def test_an_unusable_venv_interpreter_refuses(tmp_path: Path) -> None:
    """A venv whose interpreter does not answer is treated as the wrong one."""
    harness = UpdateHarness(tmp_path, {"README.md": "reviewed\n"})

    result = harness.run({"FLUCTARA_TEST_VENV_PYTHON": ""})

    assert result.returncode != 0
    assert "runs Python (unavailable)." in result.stderr
    assert harness.calls == ""
    assert harness.deployed_sha() == OLD_SHA


def test_a_release_without_a_python_floor_refuses(tmp_path: Path) -> None:
    """A staged project that declares no interpreter floor is not installed."""
    harness = UpdateHarness(tmp_path, {"pyproject.toml": "[project]\nname = 'fluctara'\n"})

    result = harness.run()

    assert result.returncode != 0
    assert "requires Python (undeclared)" in result.stderr
    assert harness.calls == ""
    assert harness.deployed_sha() == OLD_SHA


def test_a_patch_level_floor_matches_its_minor(tmp_path: Path) -> None:
    """A floor written with a patch level names the same interpreter minor."""
    harness = UpdateHarness(
        tmp_path,
        {"pyproject.toml": "[project]\nname = 'fluctara'\nrequires-python = \">=3.14.10\"\n"},
    )

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert harness.deployed_sha() == NEW_SHA


def test_missing_manifest_refuses_before_backup(tmp_path: Path) -> None:
    """A staged tree without its manifest is not trusted."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})
    harness.manifest.unlink()
    result = harness.run()
    assert result.returncode != 0
    assert "differs from its manifest" in result.stderr
    assert harness.calls == ""


def test_env_file_propagates_literally_through_runuser(tmp_path: Path) -> None:
    """Env values reach the app user's processes literally, quotes stripped once."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})

    result = harness.run()

    assert result.returncode == 0, result.stderr
    calls = harness.calls
    assert "SENTINEL=env-file-propagated" in calls
    assert "METACHAR=p?@ss~word*$!?`x`*" in calls
    assert "QUOTED=quoted value" in calls


def test_malformed_env_line_is_reported_and_skipped(tmp_path: Path) -> None:
    """A line whose key is not an identifier is skipped with a warning."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})
    with harness.env_file.open("a") as env:
        env.write("not-a-key=value\n# comment\n\n")

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert "skipping malformed env line" in result.stderr


def test_missing_claim_lifecycle_database_aborts_before_backup(tmp_path: Path) -> None:
    """Every protected database path must be configured before anything is touched."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})
    harness.env_file.write_text(
        "\n".join(
            line
            for line in harness.env_file.read_text().splitlines()
            if not line.startswith("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH=")
        )
        + "\n"
    )

    result = harness.run()

    assert result.returncode != 0
    assert "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH must be set" in result.stderr
    assert "sqlite-backup" not in harness.calls
    assert (harness.app_dir / "README.md").read_text() == "base\n"


def test_dry_run_failure_aborts_before_restart(tmp_path: Path) -> None:
    """A release that cannot import never restarts the service or claims to be deployed."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})

    result = harness.run({"FLUCTARA_TEST_FAIL_DRYRUN": "1"})

    assert result.returncode != 0
    assert "systemctl restart" not in harness.calls
    assert harness.deployed_sha() == OLD_SHA
    assert harness.staged.exists()


def test_a_service_reporting_another_release_fails_the_update(tmp_path: Path) -> None:
    """A healthy service that did not start from the new tree fails and keeps the staged tree."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})

    result = harness.run({"FLUCTARA_TEST_SERVED_RELEASE": OLD_SHA})

    assert result.returncode != 0
    assert f"reports release {OLD_SHA}, not {NEW_SHA}" in result.stderr
    assert "Update Complete" not in result.stdout
    assert harness.staged.exists()


def test_a_service_without_a_release_record_fails_the_update(tmp_path: Path) -> None:
    """A service that reports no recorded release cannot confirm the update."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})

    result = harness.run({"FLUCTARA_TEST_SERVED_RELEASE": "unrecorded"})

    assert result.returncode != 0
    assert f"reports release unrecorded, not {NEW_SHA}" in result.stderr
    assert harness.staged.exists()


def test_unhealthy_service_fails_after_timeout(tmp_path: Path) -> None:
    """A service that never answers fails the update and keeps the staged tree."""
    harness = UpdateHarness(tmp_path, {"README.md": "x\n"})

    result = harness.run({"FLUCTARA_TEST_UNHEALTHY": "1"})

    assert result.returncode != 0
    assert "not healthy within 4s" in result.stderr
    assert "systemctl status fluctara --no-pager" in harness.calls
    assert harness.deployed_sha() == NEW_SHA
    assert harness.staged.exists()
