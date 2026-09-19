# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Deploy Update Script
"""Hermetic tests for ``deploy/update.sh`` (layout-robust production update).

Runs the real script against a disposable git checkout with stubbed system
binaries (``runuser``/``systemctl``/``curl``) and a stubbed venv, so no root,
network, or real service is involved.  Covers the split prod layout (checkout
above APP_DIR) and the unified layout, the conditional maturin/alembic skips,
the force-flag overrides, env-file propagation through ``runuser``, and the
abort-before-restart failure paths.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
UPDATE_SH = REPO_ROOT / "deploy" / "update.sh"

HEALTH_JSON = '{"status": "ok", "version": "9.9.9"}'


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _write_stub(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


class DeployHarness:
    """Disposable prod-like layout driving the real update.sh."""

    def __init__(self, tmp_path: Path, split: bool) -> None:
        self.tmp = tmp_path
        self.call_log = tmp_path / "calls.log"
        self.call_log.write_text("")

        self.origin = tmp_path / "origin"
        self.origin.mkdir()
        self._seed_origin()

        self.checkout = tmp_path / "srv" / "fluctara"
        self.checkout.parent.mkdir()
        _git(tmp_path, "clone", "--quiet", str(self.origin), str(self.checkout))

        self.app_dir = self.checkout / "app" if split else self.checkout
        self.venv_bin = self.app_dir / ".venv" / "bin"
        self.venv_bin.mkdir(parents=True)
        self._seed_venv()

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

    def _seed_origin(self) -> None:
        _git(self.tmp, "init", "--quiet", "--initial-branch=main", str(self.origin))
        files = {
            ".gitignore": "app/\n.venv/\n",
            "pyproject.toml": "[project]\nname = 'fluctara'\n",
            "alembic.ini": "[alembic]\n",
            "README.md": "base\n",
            "fluctara-rs/src/lib.rs": "// base\n",
            "src/fluctara/db/migrations/env.py": "# base\n",
            "validation/scripts/smoke_test.py": "print('smoke')\n",
        }
        for rel, content in files.items():
            target = self.origin / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        _git(self.origin, "add", "-A")
        _git(self.origin, "commit", "--quiet", "-m", "base")

    def _seed_venv(self) -> None:
        # activate must put the stub venv binaries on PATH, as a real venv does.
        (self.venv_bin / "activate").write_text(
            f'export VIRTUAL_ENV="{self.venv_bin.parent}"\nexport PATH="{self.venv_bin}:$PATH"\n'
        )
        logger = (
            f'echo "$(basename "$0") $* '
            f"SENTINEL=${{FLUCTARA_TEST_SENTINEL:-unset}} "
            f"METACHAR=${{FLUCTARA_TEST_METACHAR:-unset}} "
            f'QUOTED=${{FLUCTARA_TEST_QUOTED:-unset}}" >> "{self.call_log}"\n'
        )
        for name in ("pip", "python", "fluctara", "maturin", "alembic"):
            _write_stub(self.venv_bin / name, logger)

    def _seed_system_stubs(self) -> None:
        # runuser: drop "-u <user> --" and exec the payload as the same user.
        _write_stub(
            self.stub_bin / "runuser",
            'while [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"\n',
        )
        _write_stub(
            self.stub_bin / "systemctl",
            f'echo "systemctl $*" >> "{self.call_log}"\n',
        )
        _write_stub(
            self.stub_bin / "curl",
            f'echo "curl $*" >> "{self.call_log}"\necho \'{HEALTH_JSON}\'\n',
        )
        _write_stub(
            self.stub_bin / "ssh",
            '[[ "$1" == "-T" && "$2" == "root@fixture" ]] || exit 64\nshift 2\nexec bash -c "$1"\n',
        )

    def commit_upstream(self, rel_path: str, content: str) -> None:
        target = self.origin / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        _git(self.origin, "add", "-A")
        _git(self.origin, "commit", "--quiet", "-m", f"update {rel_path}")

    def _environment(self, extra_env: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        env["PATH"] = f"{self.stub_bin}:{env['PATH']}"
        env.update(
            {
                "FLUCTARA_APP_DIR": str(self.app_dir),
                "FLUCTARA_ENV_FILE": str(self.env_file),
                "FLUCTARA_BACKUP_BASE": str(self.tmp / "backups"),
                "FLUCTARA_STAGING_BASE": str(self.tmp / "staging"),
                "FLUCTARA_HEALTH_TIMEOUT": "4",
                "FLUCTARA_RELEASE_SHA": self.origin_head(),
            }
        )
        env.update(extra_env or {})
        return env

    def run(self, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(UPDATE_SH)],
            env=self._environment(extra_env),
            capture_output=True,
            text=True,
            timeout=60,
        )

    def bootstrap(
        self, selected: str, *, dirty_operator: bool = False
    ) -> subprocess.CompletedProcess[str]:
        operator = self.tmp / "operator"
        _git(self.tmp, "clone", "--quiet", str(self.origin), str(operator))
        if dirty_operator:
            (operator / "deploy" / "update.sh").write_text("exit 91\n")
        command = (
            "set -euo pipefail; "
            f"release_sha={selected}; "
            "remote_sha=$(git ls-remote --exit-code origin refs/heads/main | awk '{print $1}'); "
            '[[ "${remote_sha}" == "${release_sha}" ]]; '
            'git show "${release_sha}:deploy/update.sh" | '
            'ssh -T root@fixture "FLUCTARA_RELEASE_SHA=${release_sha} bash -s"'
        )
        return subprocess.run(
            ["bash", "-c", command],
            cwd=operator,
            env=self._environment(),
            capture_output=True,
            text=True,
            timeout=60,
        )

    @property
    def calls(self) -> str:
        return self.call_log.read_text()

    def head(self) -> str:
        return _git(self.checkout, "rev-parse", "HEAD")

    def origin_head(self) -> str:
        return _git(self.origin, "rev-parse", "HEAD")


def test_split_layout_docs_change_skips_rust_and_migrations(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    harness.commit_upstream("README.md", "docs only\n")

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert harness.head() == harness.origin_head()
    calls = harness.calls
    assert "fluctara ops sqlite-backup" in calls
    assert "--database rights=" in calls
    assert "--database delivery=" in calls
    assert "--database evidence-graph=" in calls
    assert "--database claim-lifecycle=" in calls
    assert "--database app=" in calls
    assert "pip install -e .[all]" in calls
    assert "maturin" not in calls
    assert "sqlite-safety-gate" not in calls
    assert "alembic" not in calls
    assert "systemctl restart fluctara" in calls
    assert "Rust source unchanged" in result.stdout
    assert "Migrations unchanged" in result.stdout


def test_missing_release_sha_refuses_before_backup(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    result = harness.run({"FLUCTARA_RELEASE_SHA": ""})
    assert result.returncode != 0
    assert "FLUCTARA_RELEASE_SHA must be" in result.stderr
    assert harness.calls == ""


def test_wrong_remote_tip_refuses_before_backup(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    selected = harness.origin_head()
    harness.commit_upstream("README.md", "later unreviewed tip\n")
    result = harness.run({"FLUCTARA_RELEASE_SHA": selected})
    assert result.returncode != 0
    assert "origin/main tip differs" in result.stderr
    assert harness.head() == selected
    assert harness.calls == ""


def test_dirty_checkout_refuses_before_backup(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    (harness.checkout / "README.md").write_text("local overlay\n")
    result = harness.run()
    assert result.returncode != 0
    assert "checkout must be clean" in result.stderr
    assert harness.calls == ""


def test_untracked_source_refuses_before_backup(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    (harness.checkout / "untracked.py").write_text("print('overlay')\n")
    result = harness.run()
    assert result.returncode != 0
    assert "checkout must be clean" in result.stderr
    assert harness.calls == ""


def test_pinned_git_object_bootstraps_checkout_without_new_updater(tmp_path: Path) -> None:
    """The first guarded update executes the selected object, not the stale checkout copy."""
    harness = DeployHarness(tmp_path, split=True)
    assert not (harness.checkout / "deploy" / "update.sh").exists()
    harness.commit_upstream("deploy/update.sh", UPDATE_SH.read_text(encoding="utf-8"))
    selected = harness.origin_head()

    result = harness.bootstrap(selected, dirty_operator=True)

    assert result.returncode == 0, result.stderr
    assert harness.head() == selected
    assert "fluctara ops sqlite-backup" in harness.calls
    assert "systemctl restart fluctara" in harness.calls
    assert (
        (harness.checkout / "deploy" / "update.sh")
        .read_text(encoding="utf-8")
        .startswith("#!/usr/bin/env bash")
    )


def test_pinned_git_object_refuses_later_remote_tip_before_backup(tmp_path: Path) -> None:
    """The selected command refuses a newer remote main before contacting production."""
    harness = DeployHarness(tmp_path, split=True)
    harness.commit_upstream("deploy/update.sh", UPDATE_SH.read_text(encoding="utf-8"))
    selected = harness.origin_head()
    harness.commit_upstream("README.md", "later unreviewed tip\n")

    result = harness.bootstrap(selected)

    assert result.returncode != 0
    assert "=== Fluctara Update ===" not in result.stdout
    assert harness.head() != harness.origin_head()
    assert harness.calls == ""


def test_split_layout_rust_and_migration_change_runs_full_path(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    harness.commit_upstream("fluctara-rs/src/lib.rs", "// changed\n")
    harness.commit_upstream("src/fluctara/db/migrations/0002_new.py", "# new\n")

    result = harness.run()

    assert result.returncode == 0, result.stderr
    calls = harness.calls
    assert "maturin develop --release" in calls
    assert "fluctara ops sqlite-safety-gate" in calls
    assert "--database rights=" in calls
    assert "--database delivery=" in calls
    assert "--database evidence-graph=" in calls
    assert "--database claim-lifecycle=" in calls
    assert "--database app=" in calls
    assert "alembic upgrade head" in calls
    # Rehearsal gates the live migration; both precede the restart.
    gate = calls.index("sqlite-safety-gate")
    live = calls.index("alembic upgrade head")
    restart = calls.index("systemctl restart")
    assert gate < live < restart


def test_unified_layout_still_works(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=False)
    harness.commit_upstream("README.md", "docs only\n")

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert harness.head() == harness.origin_head()
    assert "systemctl restart fluctara" in harness.calls


def test_force_flags_override_skips(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    harness.commit_upstream("README.md", "docs only\n")

    result = harness.run(extra_env={"FLUCTARA_FORCE_RUST": "1", "FLUCTARA_FORCE_MIGRATE": "1"})

    assert result.returncode == 0, result.stderr
    calls = harness.calls
    assert "maturin develop --release" in calls
    assert "sqlite-safety-gate" in calls
    assert "alembic upgrade head" in calls


def test_env_file_propagates_through_runuser(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    harness.commit_upstream("README.md", "docs only\n")

    result = harness.run()

    assert result.returncode == 0, result.stderr
    # The backup step runs the app user's binary with the root-sourced env.
    backup_line = next(line for line in harness.calls.splitlines() if "sqlite-backup" in line)
    assert "SENTINEL=env-file-propagated" in backup_line


def test_env_values_with_shell_metacharacters_survive_literally(tmp_path: Path) -> None:
    """The env file is read the way systemd reads it: literally, no expansion."""
    harness = DeployHarness(tmp_path, split=True)
    harness.commit_upstream("README.md", "docs only\n")

    result = harness.run()

    assert result.returncode == 0, result.stderr
    backup_line = next(line for line in harness.calls.splitlines() if "sqlite-backup" in line)
    assert "METACHAR=p?@ss~word*$!?`x`*" in backup_line
    assert "QUOTED=quoted value" in backup_line


def test_missing_claim_lifecycle_database_aborts_before_backup(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    env_text = harness.env_file.read_text(encoding="utf-8")
    harness.env_file.write_text(
        "\n".join(
            line
            for line in env_text.splitlines()
            if not line.startswith("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH=")
        )
        + "\n",
        encoding="utf-8",
    )

    result = harness.run()

    assert result.returncode != 0
    assert "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH must be set" in result.stderr
    assert "sqlite-backup" not in harness.calls
    assert "systemctl restart" not in harness.calls


def test_dry_run_failure_aborts_before_restart(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    harness.commit_upstream("README.md", "docs only\n")
    _write_stub(
        harness.venv_bin / "python",
        f'echo "python $*" >> "{harness.call_log}"\nexit 1\n',
    )

    result = harness.run()

    assert result.returncode != 0
    assert "systemctl restart" not in harness.calls


def test_unhealthy_service_fails_after_timeout(tmp_path: Path) -> None:
    harness = DeployHarness(tmp_path, split=True)
    harness.commit_upstream("README.md", "docs only\n")
    _write_stub(
        harness.stub_bin / "curl",
        f'echo "curl $*" >> "{harness.call_log}"\nexit 7\n',
    )

    result = harness.run()

    assert result.returncode != 0
    assert "not healthy within" in result.stderr
    assert "systemctl restart fluctara" in harness.calls
