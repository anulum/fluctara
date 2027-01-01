# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production setup script tests
"""Hermetic tests for ``deploy/setup.sh`` (first provisioning on the shared host).

The real script runs against disposable directories with stubbed system
commands (package manager, user management, ``runuser``, ``install``,
``chown``, ``systemctl``, the rustup download, ``python3`` and ``uv``), so the
provisioning order, the written environment file and systemd units, the
literal environment loading and the refusals are exercised without root.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from tests.integration.test_deploy_update_script import PRODUCTION_PYTHON

REPO_ROOT = Path(__file__).resolve().parents[2]
SETUP_SH = REPO_ROOT / "deploy" / "setup.sh"
SHA = "e" * 40


def _write_stub(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


def _manifest_of(root: Path) -> str:
    result = subprocess.run(
        ["bash", "-c", "find . -type f -print0 | sort -z | xargs -0 -r sha256sum"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


class SetupHarness:
    """A staged release and empty host directories for one provisioning run."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.call_log = tmp_path / "calls.log"
        self.call_log.write_text("")
        self.home = tmp_path / "home" / "fluctara"
        self.home.mkdir(parents=True)
        self.app_dir = tmp_path / "opt" / "fluctara" / "app"
        self.data_dir = tmp_path / "var" / "lib" / "fluctara"
        self.config_dir = tmp_path / "etc" / "fluctara"
        self.systemd_dir = tmp_path / "etc" / "systemd" / "system"
        self.systemd_dir.mkdir(parents=True)

        self.staged = tmp_path / "releases" / SHA
        for rel, content in {
            "pyproject.toml": "[project]\nname = 'fluctara'\n",
            "fluctara-rs/crates/fluctara-python/Cargo.toml": "[package]\n",
            "README.md": "release\n",
        }.items():
            target = self.staged / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        (self.staged / "deploy").mkdir()
        for name in (
            "consent_proof_units.sh",
            "env_file.sh",
            "python_environment.sh",
            "user_statistics_units.sh",
        ):
            shutil.copyfile(REPO_ROOT / "deploy" / name, self.staged / "deploy" / name)
        self.manifest = tmp_path / "releases" / f"{SHA}.sha256"
        self.manifest.write_text(_manifest_of(self.staged))

        self.stub_bin = tmp_path / "bin"
        self.stub_bin.mkdir()
        self._seed_stubs()

    def _seed_stubs(self) -> None:
        log = f'echo "$(basename "$0") $*" >> "{self.call_log}"\n'
        for name in ("apt-get", "useradd", "chown", "systemctl"):
            _write_stub(self.stub_bin / name, log)
        _write_stub(self.stub_bin / "id", log + 'exit "${FLUCTARA_TEST_USER_EXISTS:-1}"\n')
        _write_stub(
            self.stub_bin / "runuser",
            'while [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"\n',
        )
        # install -d [-o u -g g] -m mode dir: create the directory, ownership is the host's job.
        _write_stub(self.stub_bin / "install", log + 'mkdir -p "${@: -1}"\n')
        # The rustup download: an installer that puts a cargo binary into $HOME.
        self.rustup = self.tmp / "rustup-init"
        _write_stub(
            self.rustup,
            log
            + 'mkdir -p "$HOME/.cargo/bin"\n'
            + "printf '#!/bin/sh\\n' > \"$HOME/.cargo/bin/cargo\"\n"
            + 'chmod +x "$HOME/.cargo/bin/cargo"\n',
        )
        _write_stub(
            self.stub_bin / "curl",
            log + 'while [ "$1" != "-o" ]; do shift; done\n' + f'cat "{self.rustup}" > "$2"\n',
        )
        venv_logger = (
            'echo "$(basename "$0") $* HOME=$HOME JOBS=${CARGO_BUILD_JOBS:-unset} '
            'DB=${FLUCTARA_DB_PATH:-unset} SECRET=${FLUCTARA_TEST_SECRET:-unset}"'
            f' >> "{self.call_log}"\n'
        )
        # The uv bootstrap: python3 -m venv, then pip installs the locked uv into it.
        _write_stub(
            self.stub_bin / "python3",
            log
            + '[[ "$1" == -m && "$2" == venv ]] || exit 2\n'
            + 'mkdir -p "$3/bin"\n'
            + "cat > \"$3/bin/pip\" <<'PIP'\n#!/usr/bin/env bash\n"
            + log
            + 'uv_bin="$(dirname "$0")/uv"\n'
            + 'cp "${FLUCTARA_TEST_UV_STUB}" "$uv_bin"\nchmod +x "$uv_bin"\n'
            + "PIP\n"
            + 'chmod +x "$3/bin/pip"\n',
        )
        # uv: "python install" is logged; "venv ... DIR" creates the app venv.
        self.uv_stub = self.tmp / "uv-stub"
        self.uv_stub.write_text(
            "#!/usr/bin/env bash\n"
            + log.replace('$(basename "$0")', "uv")
            + 'echo "uv-env UV_PYTHON_INSTALL_DIR=${UV_PYTHON_INSTALL_DIR:-unset}"'
            + f' >> "{self.call_log}"\n'
            + '[[ "$1" == python && "$2" == install ]] && exit 0\n'
            + '[[ "$1" == venv ]] || exit 2\n'
            + 'target="${@: -1}"\n'
            + 'mkdir -p "$target/bin"\n'
            + 'printf \'export PATH="%s/bin:$PATH"\\n\' "$target" > "$target/bin/activate"\n'
            + "for tool in pip python maturin alembic uvicorn fluctara; do\n"
            + "  cat > \"$target/bin/$tool\" <<'TOOL'\n#!/usr/bin/env bash\n"
            + venv_logger
            + "TOOL\n"
            + '  chmod +x "$target/bin/$tool"\n'
            + "done\n"
        )
        self.uv_stub.chmod(0o755)

    def run(self, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Run the real setup.sh with the harness directories."""
        env = os.environ.copy()
        env["PATH"] = f"{self.stub_bin}:{env['PATH']}"
        env["FLUCTARA_TEST_UV_STUB"] = str(self.uv_stub)
        env["FLUCTARA_RUSTUP_SHA256"] = hashlib.sha256(self.rustup.read_bytes()).hexdigest()
        env.update(
            {
                "FLUCTARA_RELEASE_SHA": SHA,
                "FLUCTARA_STAGED_TREE": str(self.staged),
                "FLUCTARA_APP_HOME": str(self.home),
                "FLUCTARA_APP_DIR": str(self.app_dir),
                "FLUCTARA_DATA_DIR": str(self.data_dir),
                "FLUCTARA_BACKUP_DIR": str(self.tmp / "var" / "backups" / "fluctara"),
                "FLUCTARA_LOG_DIR": str(self.tmp / "var" / "log" / "fluctara"),
                "FLUCTARA_CONFIG_DIR": str(self.config_dir),
                "FLUCTARA_SYSTEMD_DIR": str(self.systemd_dir),
            }
        )
        env.update(extra_env or {})
        return subprocess.run(
            ["bash", str(SETUP_SH)], env=env, capture_output=True, text=True, timeout=300
        )

    @property
    def calls(self) -> str:
        """Every stubbed command the run invoked, one per line."""
        return self.call_log.read_text()

    @property
    def env_file(self) -> Path:
        """The environment file setup writes or keeps."""
        return self.config_dir / "fluctara.env"


def test_fresh_host_is_provisioned_in_order(tmp_path: Path) -> None:
    """A fresh host gets user, toolchain, tree, venv, extension, data, env, units, service."""
    harness = SetupHarness(tmp_path)

    result = harness.run()

    assert result.returncode == 0, result.stderr
    calls = harness.calls
    assert "apt-get install -y" in calls and " rsync" in calls
    assert "useradd -r -m -d" in calls
    assert "/rustup/archive/1.29.4/x86_64-unknown-linux-gnu/rustup-init" in calls
    assert "rustup-init -y --profile minimal" in calls
    assert (harness.home / ".cargo" / "bin" / "cargo").exists()
    assert (harness.app_dir / "README.md").read_text() == "release\n"
    assert (harness.app_dir / "DEPLOYED_SHA").read_text() == SHA + "\n"
    assert (
        f"maturin develop --release -m crates/fluctara-python/Cargo.toml HOME={harness.home} JOBS=2"
        in calls
    )
    assert "alembic upgrade head" in calls
    assert f"DB={harness.data_dir}/app.db" in calls
    uv_env = harness.home / ".local" / "share" / "fluctara-uv"
    assert f"--require-hashes -r {harness.app_dir}/deploy/requirements-uv.txt" in calls
    # The units hide /home from the service, so its interpreter lies beside the application.
    assert f"uv-env UV_PYTHON_INSTALL_DIR={harness.app_dir.parent}/python" in calls
    assert f"--managed-python --python {PRODUCTION_PYTHON} {harness.app_dir}/.venv\n" in calls
    assert (uv_env / "bin" / "uv").exists()
    lock = "pip install --require-hashes -r docs/trust/sbom/requirements-runtime-py3.14.txt"
    installs = [
        calls.index("pip install --quiet maturin==1.17.3"),
        calls.index(lock),
        calls.index("pip install --no-deps -e ."),
        calls.index("maturin develop"),
    ]
    assert installs == sorted(installs)
    assert ".[all]" not in calls
    order = [
        calls.index("apt-get install"),
        calls.index("useradd"),
        calls.index("python3 -m venv"),
        calls.index(f"uv python install {PRODUCTION_PYTHON}"),
        calls.index(f"uv venv --seed --clear --managed-python --python {PRODUCTION_PYTHON}"),
        calls.index("maturin develop"),
        calls.index("alembic upgrade head"),
        calls.index("systemctl enable --now fluctara.service"),
    ]
    assert order == sorted(order)
    assert "systemctl enable --now fluctara-mail-deliver.timer" in calls
    assert "systemctl enable --now fluctara-user-statistics.timer" in calls
    assert "systemctl enable --now fluctara-consent-proof-retention.timer" in calls
    assert "Setup Complete" in result.stdout


def test_a_rust_installer_with_another_digest_never_runs(tmp_path: Path) -> None:
    """The setup stops before the application tree when the download is not the pinned one."""
    harness = SetupHarness(tmp_path)

    result = harness.run({"FLUCTARA_RUSTUP_SHA256": "0" * 64})

    assert result.returncode != 0
    assert "rustup-init: FAILED" in result.stdout
    assert "rustup-init -y" not in harness.calls
    assert not (harness.home / ".cargo").exists()
    assert not harness.app_dir.exists()


def _run_with_written_environment(
    harness: SetupHarness, script: str
) -> subprocess.CompletedProcess[str]:
    """Run ``script`` with only the settings that the setup wrote."""
    return subprocess.run(
        [
            "bash",
            "-ec",
            'source "$1"; load_systemd_env_file "$2"; exec "$3" -c "$4"',
            "--",
            str(REPO_ROOT / "deploy" / "env_file.sh"),
            str(harness.env_file),
            sys.executable,
            script,
        ],
        cwd=harness.tmp,
        env={"PATH": os.defpath, "PYTHONPATH": str(REPO_ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=300,
    )


def test_environment_template_has_fresh_secrets_paths_and_grant_names(tmp_path: Path) -> None:
    """The first env file is root-only, with independent keys and named grants."""
    harness = SetupHarness(tmp_path)

    result = harness.run()

    assert result.returncode == 0, result.stderr
    text = harness.env_file.read_text()
    assert oct(harness.env_file.stat().st_mode & 0o777) == "0o600"
    key_names = ("AUTH_SECRET", "PRIVACY_HMAC_KEY", "PHI_ENCRYPTION_KEY")
    keys = [re.search(rf"^FLUCTARA_{name}=([0-9a-f]{{64}})$", text, re.M) for name in key_names]
    key_values = {key.group(1) for key in keys if key is not None}
    if len(key_values) != len(key_names):
        raise AssertionError("expected three distinct 32-byte generated keys")
    assert f"FLUCTARA_BILLING_DB_PATH={harness.data_dir}/billing.db" in text
    assert "FLUCTARA_MAIL_ALLOW_REAL_SEND=false" in text
    assert "# FLUCTARA_BILLING_GRANTED_ACCESS='{" in text
    assert "# FLUCTARA_OPERATOR_USERS=" in text
    assert "# FLUCTARA_COMMERCE_ASSET_ROOT=/srv/fluctara-paid-media" in text
    assert "/srv/fluctara-paid-media" in (REPO_ROOT / "deploy" / "README.md").read_text()
    assert f"chown root:fluctara {harness.env_file}." in harness.calls
    assert not list(harness.config_dir.glob("fluctara.env.*"))


def test_fresh_environment_seals_persistent_group_records(tmp_path: Path) -> None:
    """Load the actual production template and round-trip a sealed group room."""
    harness = SetupHarness(tmp_path)
    result = harness.run()
    assert result.returncode == 0, result.stderr
    script = """
from sqlalchemy import select
from fluctara.config import is_production
from fluctara.db.engine import get_session
from fluctara.db.field_seal import SEALED_PAYLOAD_PREFIX
from fluctara.db.models import GenericStore
from fluctara.sessions.group import GroupRoomManager

assert is_production()
with get_session() as db:
    room = GroupRoomManager(db=db).create_room("setup-test-user")
    stored = db.scalar(select(GenericStore.data_json).where(
        GenericStore.engine == "group",
        GenericStore.entity_type == "room",
        GenericStore.entity_id == room.room_id,
    ))
    assert stored is not None and stored.startswith(SEALED_PAYLOAD_PREFIX)
with get_session() as db:
    reopened = GroupRoomManager(db=db).refresh_room(room.room_id)
    assert reopened is not None and reopened.host_user_id == "setup-test-user"
"""
    probe = _run_with_written_environment(harness, script)
    assert probe.returncode == 0, probe.stderr


def test_fresh_environment_names_the_passkey_domain_and_origin(tmp_path: Path) -> None:
    """The settings that production requires for passkeys are in the written file."""
    harness = SetupHarness(tmp_path)
    result = harness.run()
    assert result.returncode == 0, result.stderr
    script = """
from fluctara.config import is_production, webauthn_origin, webauthn_rp_id

assert is_production()
print(webauthn_rp_id(), webauthn_origin())
"""
    probe = _run_with_written_environment(harness, script)
    assert probe.returncode == 0, probe.stderr
    assert probe.stdout.split() == ["app.fluctara.com", "https://app.fluctara.com"]


def test_setup_keeps_failed_environment_preparation_unpublished(tmp_path: Path) -> None:
    """An ownership error leaves neither the installed env nor a staging file."""
    harness = SetupHarness(tmp_path)
    _write_stub(harness.stub_bin / "chown", '[[ "$*" != *"/fluctara.env."* ]]\n')

    result = harness.run()

    assert result.returncode != 0
    assert not harness.env_file.exists()
    assert not list(harness.config_dir.glob("fluctara.env.*"))
    assert "systemctl enable" not in harness.calls


def test_api_unit_carries_proxy_headers_isolation_and_limits(tmp_path: Path) -> None:
    """The API unit trusts only the local proxy, stays read-only on code and is resource-limited."""
    harness = SetupHarness(tmp_path)

    result = harness.run()

    assert result.returncode == 0, result.stderr
    unit = (harness.systemd_dir / "fluctara.service").read_text()
    assert (
        "--proxy-headers --forwarded-allow-ips=127.0.0.1 --timeout-keep-alive 130 "
        "--ws-max-size 8388608\n" in unit
    )
    assert f"ReadOnlyPaths={harness.app_dir}" in unit
    assert f"ReadWritePaths={harness.data_dir} " in unit
    for limit in (
        "MemoryHigh=2600M",
        "MemoryMax=3G",
        "CPUQuota=300%",
        "CPUWeight=80",
        "IOWeight=60",
    ):
        assert limit in unit
    timer = (harness.systemd_dir / "fluctara-mail-deliver.timer").read_text()
    assert "OnUnitActiveSec=1min" in timer
    drain = (harness.systemd_dir / "fluctara-mail-deliver.service").read_text()
    assert "fluctara ops mail-deliver --limit 100" in drain


def test_existing_env_file_and_user_and_toolchain_are_kept(tmp_path: Path) -> None:
    """A prepared env file is read literally and kept; an existing user and toolchain stay."""
    harness = SetupHarness(tmp_path)
    harness.config_dir.mkdir(parents=True)
    prepared = (
        f"FLUCTARA_DB_PATH={harness.data_dir}/app.db\n"
        f"FLUCTARA_RIGHTS_DB_PATH={harness.data_dir}/rights.db\n"
        f"FLUCTARA_DELIVERY_DB_PATH={harness.data_dir}/delivery.db\n"
        f"FLUCTARA_EVIDENCE_GRAPH_DB_PATH={harness.data_dir}/evidence-graph.db\n"
        f"FLUCTARA_CLAIM_LIFECYCLE_DB_PATH={harness.data_dir}/claim-lifecycle.db\n"
        "FLUCTARA_TEST_SECRET=p?@ss~word*$!\n"
    )
    harness.env_file.write_text(prepared)
    (harness.home / ".cargo" / "bin").mkdir(parents=True)
    _write_stub(harness.home / ".cargo" / "bin" / "cargo", "exit 0\n")

    result = harness.run({"FLUCTARA_TEST_USER_EXISTS": "0"})

    assert result.returncode == 0, result.stderr
    assert harness.env_file.read_text() == prepared
    assert "SECRET=p?@ss~word*$!" in harness.calls
    assert "useradd" not in harness.calls
    assert "rustup" not in harness.calls


def test_provisioned_host_refuses_before_any_change(tmp_path: Path) -> None:
    """A host that already records a release is updated with release.sh, not set up again."""
    harness = SetupHarness(tmp_path)
    harness.app_dir.mkdir(parents=True)
    (harness.app_dir / "DEPLOYED_SHA").write_text("f" * 40 + "\n")

    result = harness.run()

    assert result.returncode != 0
    assert "already provisioned" in result.stderr
    assert harness.calls == ""


def test_tampered_staged_tree_refuses_before_any_change(tmp_path: Path) -> None:
    """A staged tree that no longer matches its manifest is never installed."""
    harness = SetupHarness(tmp_path)
    (harness.staged / "README.md").write_text("altered\n")

    result = harness.run()

    assert result.returncode != 0
    assert "differs from its manifest" in result.stderr
    assert harness.calls == ""


def test_staged_tree_must_match_the_release(tmp_path: Path) -> None:
    """The release ID must be well formed and name the staged directory."""
    harness = SetupHarness(tmp_path)

    malformed = harness.run({"FLUCTARA_RELEASE_SHA": "e" * 12})
    other = harness.run({"FLUCTARA_RELEASE_SHA": "f" * 40})

    assert malformed.returncode != 0
    assert "FLUCTARA_RELEASE_SHA must be" in malformed.stderr
    assert other.returncode != 0
    assert "named after the SHA" in other.stderr
    assert harness.calls == ""
