# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Backend release script tests
"""Hermetic tests for ``deploy/release.sh`` (stage a published commit and apply it).

An operator clone of a disposable origin runs the real ``release.sh``. A stub
``ssh`` executes the remote commands locally against a disposable host layout,
so staging, the manifest proof and the hand-over to the release commit's own
``update.sh`` (itself real) run end to end without network, root or a service.
Stub ``systemd-run``, ``systemctl show`` and ``journalctl`` model the transient
host unit: the staged updater runs in the background, detached from the client,
and its state, exit status and log are files the client polls and reads.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_FILES = (
    "release.sh",
    "update.sh",
    "env_file.sh",
    "host_steps.sh",
    "python_environment.sh",
    "user_statistics_units.sh",
    "consent_proof_units.sh",
)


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


class ReleaseHarness:
    """Origin, operator clone and a host layout that already runs the first commit."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.call_log = tmp_path / "calls.log"
        self.call_log.write_text("")
        self.origin = tmp_path / "origin"
        self._seed_origin()
        self.operator = tmp_path / "operator"
        _git(tmp_path, "clone", "--quiet", str(self.origin), str(self.operator))

        self.stage_root = tmp_path / "host" / "releases"
        self.app_dir = tmp_path / "host" / "app"
        self.app_dir.mkdir(parents=True)
        archive = subprocess.run(
            ["git", "archive", "HEAD"], cwd=self.origin, check=True, capture_output=True
        )
        subprocess.run(["tar", "-x", "-C", str(self.app_dir)], input=archive.stdout, check=True)
        (self.app_dir / "DEPLOYED_SHA").write_text(self.origin_head() + "\n")
        self._seed_venv()
        self.units = tmp_path / "units"
        self.units.mkdir()
        self.systemd_dir = tmp_path / "systemd"
        self.systemd_dir.mkdir()
        self.stub_bin = tmp_path / "bin"
        self.stub_bin.mkdir()
        self._seed_system_stubs()
        self.env_file = tmp_path / "fluctara.env"
        databases = {
            "FLUCTARA_DB_PATH": "app",
            "FLUCTARA_AUTH_DB_PATH": "auth",
            "FLUCTARA_BILLING_DB_PATH": "billing",
            "FLUCTARA_MAIL_DB_PATH": "mail",
            "FLUCTARA_RIGHTS_DB_PATH": "rights",
            "FLUCTARA_DELIVERY_DB_PATH": "delivery",
            "FLUCTARA_EVIDENCE_GRAPH_DB_PATH": "evidence-graph",
            "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH": "claim-lifecycle",
        }
        self.env_file.write_text(
            "".join(f"{key}={tmp_path}/db/{name}.db\n" for key, name in databases.items())
        )

    def _seed_origin(self) -> None:
        _git(self.tmp, "init", "--quiet", "--initial-branch=main", str(self.origin))
        files = {
            "pyproject.toml": "[project]\nname = 'fluctara'\nrequires-python = \">=3.14\"\n",
            "README.md": "base\n",
            "fluctara-rs/src/lib.rs": "// base\n",
        }
        for rel, content in files.items():
            target = self.origin / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        (self.origin / "deploy").mkdir()
        for name in DEPLOY_FILES:
            shutil.copy2(REPO_ROOT / "deploy" / name, self.origin / "deploy" / name)
        _git(self.origin, "add", "-A")
        _git(self.origin, "commit", "--quiet", "-m", "base")

    def _seed_venv(self) -> None:
        venv_bin = self.app_dir / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        (venv_bin / "activate").write_text(f'export PATH="{venv_bin}:$PATH"\n')
        for name in ("pip", "python", "fluctara", "maturin", "alembic"):
            _write_stub(venv_bin / name, f'echo "$(basename "$0") $*" >> "{self.call_log}"\n')
        # The updater's interpreter probe answers with the project's Python floor, unlogged.
        _write_stub(
            venv_bin / "python",
            '[[ "$*" == *version_info* ]] && { echo 3.14.0; exit 0; }\n'
            f'echo "$(basename "$0") $*" >> "{self.call_log}"\n',
        )

    def _seed_system_stubs(self) -> None:
        # ssh -i <key> -o <opt> -o <opt> <host> <command>: run the command locally.
        _write_stub(
            self.stub_bin / "ssh",
            'while [[ "$1" == -* ]]; do shift 2; done\n'
            '[[ "$1" == root@fixture ]] || exit 64\n'
            f'echo "ssh $2" >> "{self.call_log}"\n'
            'if [[ "${FLUCTARA_TEST_FLAKY_POLL:-0}" == 1 && "$2" == *"SubState"* ]]; then\n'
            f'  if [[ ! -e "{self.units}/.flaked" ]]; then\n'
            f'    touch "{self.units}/.flaked"; exit 255\n'
            "  fi\n"
            "fi\n"
            'bash -c "$2"; rc=$?\n'
            'if [[ "${FLUCTARA_TEST_TAMPER:-0}" == 1 && "$2" == *"tar -x"* ]]; then\n'
            '  echo altered >> "$(ls -d "${FLUCTARA_RELEASE_STAGE_ROOT}"/*/ | head -1)README.md"\n'
            "fi\n"
            "exit $rc\n",
        )
        # systemd-run --unit=<u> [--opt] [-p K=V]... <command>: run the command in the
        # background like a transient unit; Environment= properties except HOME are
        # exported (the host HOME is not the test's). State, status and log are files.
        _write_stub(
            self.stub_bin / "systemd-run",
            'unit=""\n'
            'while [[ $# -gt 0 && "$1" == -* ]]; do\n'
            '  case "$1" in\n'
            '    --unit=*) unit="${1#--unit=}"; shift ;;\n'
            '    -p) kv="${2#Environment=}"\n'
            '        if [[ "$2" == Environment=* && "${kv%%=*}" != HOME ]]; then export "$kv"; fi\n'
            "        shift 2 ;;\n"
            "    *) shift ;;\n"
            "  esac\n"
            "done\n"
            f'echo "systemd-run $unit $*" >> "{self.call_log}"\n'
            f'u="{self.units}/$unit"\n'
            'echo running > "$u.state"\n'
            '( "$@" > "$u.log" 2>&1; rc=$?; echo "$rc" > "$u.status"\n'
            '  if [[ $rc -eq 0 ]]; then echo exited; else echo failed; fi > "$u.state"\n'
            ") > /dev/null 2>&1 < /dev/null &\n",
        )
        _write_stub(
            self.stub_bin / "journalctl",
            f'echo "journalctl $*" >> "{self.call_log}"\ncat "{self.units}/$2.log"\n',
        )
        _write_stub(
            self.stub_bin / "runuser",
            'while [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"\n',
        )
        _write_stub(
            self.stub_bin / "systemctl",
            f'echo "systemctl $*" >> "{self.call_log}"\n'
            # The mail, statistics and consent-proof jobs of the host are not running.
            'if [[ "$2" == --property=ActiveState ]]; then echo inactive\n'
            'elif [[ "$1" == show ]]; then\n'
            '  unit="${!#}"\n'
            '  case "$3" in\n'
            f'    SubState) cat "{self.units}/$unit.state" 2>/dev/null || echo dead ;;\n'
            f'    ExecMainStatus) cat "{self.units}/$unit.status" 2>/dev/null || echo 0 ;;\n'
            "  esac\n"
            "fi\n",
        )
        # install -d -o <user> -g <group> -m <mode> <dir>: ownership is the host's job.
        _write_stub(self.stub_bin / "install", 'mkdir -p "${@: -1}"\n')
        # Like the service, report the release recorded in the tree it started from.
        _write_stub(
            self.stub_bin / "curl",
            f'release="$(cat "{self.app_dir}/DEPLOYED_SHA" 2>/dev/null)"\n'
            'printf \'{"status": "ok", "version": "9.9.9", "release": "%s"}\\n\' "$release"\n',
        )

    def commit_upstream(self, rel_path: str, content: str) -> str:
        """Commit a change on origin and let the operator clone see it."""
        target = self.origin / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        _git(self.origin, "add", "-A")
        _git(self.origin, "commit", "--quiet", "-m", f"update {rel_path}")
        _git(self.operator, "pull", "--quiet", "--ff-only")
        return self.origin_head()

    def origin_head(self) -> str:
        """The commit origin/main points to."""
        return _git(self.origin, "rev-parse", "HEAD")

    def run(
        self, sha: str, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run the operator clone's release.sh for one commit."""
        env = os.environ.copy()
        env["PATH"] = f"{self.stub_bin}:{env['PATH']}"
        env.update(
            {
                "FLUCTARA_RELEASE_SHA": sha,
                "TMPDIR": str(self.tmp),
                "FLUCTARA_DEPLOY_HOST": "root@fixture",
                "FLUCTARA_SSH_KEY": str(self.tmp / "unused_key"),
                "FLUCTARA_RELEASE_STAGE_ROOT": str(self.stage_root),
                "FLUCTARA_APP_DIR": str(self.app_dir),
                "FLUCTARA_APP_HOME": str(self.tmp),
                "FLUCTARA_ENV_FILE": str(self.env_file),
                "FLUCTARA_BACKUP_BASE": str(self.tmp / "backups"),
                "FLUCTARA_STAGING_BASE": str(self.tmp / "staging"),
                "FLUCTARA_HEALTH_TIMEOUT": "4",
                "FLUCTARA_APPLY_POLL_SECONDS": "1",
                "FLUCTARA_SYSTEMD_DIR": str(self.systemd_dir),
            }
        )
        env.update(extra_env or {})
        return subprocess.run(
            ["bash", str(self.operator / "deploy" / "release.sh")],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )

    @property
    def calls(self) -> str:
        """Every stubbed command the run invoked, one per line."""
        return self.call_log.read_text()

    def wait_for_units(self, timeout: float = 120.0) -> None:
        """Wait until every stub unit has finished, so nothing writes after the test."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            states = [path.read_text().strip() for path in self.units.glob("*.state")]
            if all(state != "running" for state in states):
                return
            time.sleep(0.2)
        raise AssertionError("a stub release unit was still running")

    def deployed_sha(self) -> str:
        """The release the host application directory records."""
        return (self.app_dir / "DEPLOYED_SHA").read_text().strip()


def test_published_commit_is_staged_verified_and_applied(tmp_path: Path) -> None:
    """The published tip reaches the host tree through the manifest proof and update.sh."""
    harness = ReleaseHarness(tmp_path)
    sha = harness.commit_upstream("README.md", "release notes\n")

    result = harness.run(sha)

    assert result.returncode == 0, result.stderr
    assert "staged and verified" in result.stdout
    assert f"Deployed: {sha}" in result.stdout
    assert f"host unit fluctara-release-{sha[:12]}-" in result.stdout
    assert "finished successfully" in result.stdout
    assert (harness.app_dir / "README.md").read_text() == "release notes\n"
    assert harness.deployed_sha() == sha
    lines = harness.calls.splitlines()
    assert lines.index("systemctl stop fluctara") < lines.index("systemctl restart fluctara")
    assert f"systemd-run fluctara-release-{sha[:12]}-" in harness.calls
    assert f"systemctl stop fluctara-release-{sha[:12]}-" in harness.calls
    assert not (harness.stage_root / sha).exists()
    # The release installs the daily statistics snapshot units from the staged tree.
    service = (harness.systemd_dir / "fluctara-user-statistics.service").read_text()
    timer = (harness.systemd_dir / "fluctara-user-statistics.timer").read_text()
    assert f"ExecStart={harness.app_dir}/.venv/bin/fluctara ops user-statistics-snapshot" in service
    assert "OnCalendar=*-*-* 00:15:00 UTC" in timer
    assert "systemctl enable --now fluctara-user-statistics.timer" in harness.calls
    # ... and the daily consent-proof retention sweep (RET-CONSENT-PROOF).
    sweep = (harness.systemd_dir / "fluctara-consent-proof-retention.service").read_text()
    sweep_timer = (harness.systemd_dir / "fluctara-consent-proof-retention.timer").read_text()
    assert f"ExecStart={harness.app_dir}/.venv/bin/fluctara ops consent-proof-retention" in sweep
    assert "OnCalendar=*-*-* 00:45:00 UTC" in sweep_timer
    assert "systemctl enable --now fluctara-consent-proof-retention.timer" in harness.calls


def test_release_runs_the_committed_updater_not_the_working_copy(tmp_path: Path) -> None:
    """An edited, uncommitted updater in the operator clone never reaches the host."""
    harness = ReleaseHarness(tmp_path)
    sha = harness.commit_upstream("README.md", "release notes\n")
    (harness.operator / "deploy" / "update.sh").write_text("exit 91\n")

    result = harness.run(sha)

    assert result.returncode == 0, result.stderr
    assert harness.deployed_sha() == sha


def test_unpublished_commit_refuses_before_any_host_contact(tmp_path: Path) -> None:
    """A commit that origin/main does not point to is never staged."""
    harness = ReleaseHarness(tmp_path)
    older = harness.origin_head()
    harness.commit_upstream("README.md", "later\n")

    result = harness.run(older)

    assert result.returncode != 0
    assert "is not FLUCTARA_RELEASE_SHA" in result.stderr
    assert harness.calls == ""


def test_unknown_commit_refuses(tmp_path: Path) -> None:
    """A well-formed ID that is not a commit here is refused."""
    harness = ReleaseHarness(tmp_path)
    result = harness.run("d" * 40)
    assert result.returncode != 0
    assert "is not a commit in this repository" in result.stderr
    assert harness.calls == ""


def test_malformed_sha_refuses(tmp_path: Path) -> None:
    """Only a full lowercase 40-character ID is accepted."""
    harness = ReleaseHarness(tmp_path)
    result = harness.run(harness.origin_head()[:12])
    assert result.returncode != 0
    assert "FLUCTARA_RELEASE_SHA must be" in result.stderr
    assert harness.calls == ""


def test_invalid_scratch_refuses_before_any_host_contact(tmp_path: Path) -> None:
    """Require an absolute work-volume path even when TMPDIR follows a symlink."""
    harness = ReleaseHarness(tmp_path)
    root_link = tmp_path / "root-link"
    root_link.symlink_to("/", target_is_directory=True)
    for selected, diagnostic in (
        ("", "TMPDIR must name an existing absolute release scratch directory"),
        ("relative", "TMPDIR must name an existing absolute release scratch directory"),
        (
            str(tmp_path / "missing"),
            "TMPDIR must name an existing absolute release scratch directory",
        ),
        ("/", "TMPDIR must be on a separate work volume"),
        (str(root_link), "TMPDIR must be on a separate work volume"),
        ("/proc", "TMPDIR must be on a persistent local filesystem"),
    ):
        result = harness.run(harness.origin_head(), {"TMPDIR": selected})
        assert result.returncode == 1
        assert diagnostic in result.stderr
        assert harness.calls == ""


def test_tree_altered_in_transit_is_never_applied(tmp_path: Path) -> None:
    """A staged tree that differs from the local manifest stops before update.sh runs."""
    harness = ReleaseHarness(tmp_path)
    previous = harness.origin_head()
    sha = harness.commit_upstream("README.md", "release notes\n")

    result = harness.run(sha, {"FLUCTARA_TEST_TAMPER": "1"})

    assert result.returncode != 0
    assert "differs from the release manifest" in result.stderr
    assert "systemd-run" not in harness.calls
    assert harness.deployed_sha() == previous
    assert (harness.app_dir / "README.md").read_text() == "base\n"


def test_stage_only_leaves_a_verified_tree_for_setup(tmp_path: Path) -> None:
    """First provisioning stages and proves the tree, then stops."""
    harness = ReleaseHarness(tmp_path)
    sha = harness.commit_upstream("README.md", "first release\n")

    result = harness.run(sha, {"FLUCTARA_STAGE_ONLY": "1"})

    assert result.returncode == 0, result.stderr
    assert "Staged only" in result.stdout
    staged = harness.stage_root / sha
    assert (staged / "README.md").read_text() == "first release\n"
    assert (staged / "deploy" / "update.sh").exists()
    assert (harness.stage_root / f"{sha}.sha256").exists()
    assert "systemd-run" not in harness.calls
    assert harness.deployed_sha() != sha


def test_failed_updater_fails_the_release_and_shows_its_log(tmp_path: Path) -> None:
    """A unit that ends failed is a failed release; its log reaches the operator."""
    harness = ReleaseHarness(tmp_path)
    previous = harness.origin_head()
    sha = harness.commit_upstream("deploy/update.sh", "echo updater refused the release\nexit 7\n")

    result = harness.run(sha)

    assert result.returncode != 0
    assert "updater refused the release" in result.stdout
    assert f"fluctara-release-{sha[:12]}-" in result.stderr
    assert "ended failed with status 7" in result.stderr
    assert f"systemctl stop fluctara-release-{sha[:12]}-" in harness.calls
    assert harness.deployed_sha() == previous


def test_slow_unit_outlives_the_client_wait(tmp_path: Path) -> None:
    """Past the wait limit the client stops, names the unit, and the unit still finishes."""
    harness = ReleaseHarness(tmp_path)
    sha = harness.commit_upstream("deploy/update.sh", "sleep 3\necho late finish\n")

    result = harness.run(sha, {"FLUCTARA_APPLY_TIMEOUT_SECONDS": "1"})

    assert result.returncode != 0
    assert "is still running after 1 s; it keeps running on the host" in result.stderr
    assert f"journalctl -u fluctara-release-{sha[:12]}-" in result.stderr
    assert "systemctl stop" not in harness.calls
    harness.wait_for_units()
    (log,) = harness.units.glob("*.log")
    assert log.read_text() == "late finish\n"


def test_a_failed_status_poll_does_not_fail_the_release(tmp_path: Path) -> None:
    """An unreachable host during one poll only delays the result."""
    harness = ReleaseHarness(tmp_path)
    sha = harness.commit_upstream("README.md", "release notes\n")

    result = harness.run(sha, {"FLUCTARA_TEST_FLAKY_POLL": "1"})

    assert result.returncode == 0, result.stderr
    assert (harness.units / ".flaked").exists()
    assert harness.deployed_sha() == sha
