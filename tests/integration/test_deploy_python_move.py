# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production update script tests
"""Tests for a release that moves the host to a newer Python (``deploy/update.sh``).

They run the real script on the disposable host of ``test_deploy_update_script``. The
running environment answers as Python 3.12, or as an earlier patch release of the version
the release names; stand-ins for ``python3 -m venv`` and ``uv`` create the new one, whose
programs log their calls with the prefix ``new``.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from tests.integration.test_deploy_update_script import (
    BASE_TREE,
    MIGRATION,
    NEW_SHA,
    OLD_SHA,
    PRODUCTION_PYTHON,
    UpdateHarness,
    _write_stub,
)

FLOOR = BASE_TREE["pyproject.toml"]
BUILD_SYSTEM = '[build-system]\nrequires = ["hatchling>=1.27"]\n'
OLD_PYTHON = "3.12.13"
MOVE = {"FLUCTARA_MOVE_PYTHON": "1", "FLUCTARA_TEST_VENV_PYTHON": OLD_PYTHON}
NEW_ENVIRONMENT = Path(f".venv-{PRODUCTION_PYTHON}")
#: A host on the first patch release of the series that the release names.
EARLIER_PATCH = {"FLUCTARA_TEST_VENV_PYTHON": "3.14.0"}
NOTICE = f"This release names Python {PRODUCTION_PYTHON}: FLUCTARA_MOVE_PYTHON=1 moves the host"


class MoveHarness(UpdateHarness):
    """The disposable host on Python 3.12 with a release that needs Python 3.14."""

    def __init__(self, tmp_path: Path, release: dict[str, str | None] | None = None) -> None:
        """Build the host with both environments; ``release`` adds files to the new release."""
        super().__init__(
            tmp_path,
            {"pyproject.toml": BUILD_SYSTEM + FLOOR, "README.md": "release\n", **(release or {})},
        )
        self.link = self.app_dir / ".venv"
        self.old_environment = self.app_dir / f".venv-{OLD_PYTHON}"
        self.new_environment = self.app_dir / NEW_ENVIRONMENT
        self.previous = tmp_path / "opt" / "app-previous"
        self._seed_new_environment()

    def _seed_new_environment(self) -> None:
        programs = self.tmp / "new-programs"
        programs.mkdir()
        body = (
            f'echo "new $(basename "$0") $* CWD=$PWD OFFLINE=${{PIP_NO_INDEX:-0}} '
            f'TARGET=${{CARGO_TARGET_DIR:-unset}}" >> "{self.call_log}"\n'
            'call="$(basename "$0") $*"\n'
            '[[ -z "${FLUCTARA_TEST_NEW_FAIL:-}" || "$call" != "$FLUCTARA_TEST_NEW_FAIL"* ]]\n'
        )
        for name in ("pip", "fluctara", "maturin", "alembic"):
            _write_stub(programs / name, body)
        _write_stub(
            programs / "python",
            f'[[ "$*" == *version_info* ]] && {{ echo {PRODUCTION_PYTHON}; exit 0; }}\n' + body,
        )
        uv = self.tmp / "uv-program"
        _write_stub(
            uv,
            f'echo "uv $* DIR=$UV_PYTHON_INSTALL_DIR" >> "{self.call_log}"\n'
            'if [[ "$1" == venv ]]; then\n'
            f'  mkdir -p "${{@: -1}}/bin"; cp "{programs}"/* "${{@: -1}}/bin/"\nfi\n',
        )
        # The bootstrap of uv; any other call is for the real interpreter of the host.
        _write_stub(
            self.stub_bin / "python3",
            f'[[ "$1 $2" == "-m venv" ]] || exec "{sys.executable}" "$@"\n'
            f'echo "python3 $*" >> "{self.call_log}"\nmkdir -p "$3/bin"\n'
            f'printf \'#!/bin/sh\\ncp "{uv}" "%s/bin/uv"\\n\' "$3" > "$3/bin/pip"\n'
            'chmod +x "$3/bin/pip"\n',
        )

    def move(self, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Release with the request to move the host."""
        return self.run({**MOVE, **(extra_env or {})})

    def name_environment(self, name: str) -> Path:
        """Keep the running environment under a name of its own, with ``.venv`` as the link."""
        environment = self.app_dir / name
        self.link.rename(environment)
        self.link.symlink_to(name)
        return environment

    def position(self, text: str) -> int:
        """Line number of the first call that contains the text."""
        return next(i for i, line in enumerate(self.calls.splitlines()) if text in line)


def test_the_new_environment_is_built_beside_the_running_service(tmp_path: Path) -> None:
    """Until the service stops, neither its source nor its environment changes."""
    harness = MoveHarness(tmp_path, MIGRATION)
    seen = tmp_path / "at-stop"
    look = f'cat "{harness.app_dir}/README.md" > "{seen}"; [[ ! -L "{harness.link}" ]]'

    result = harness.move({"FLUCTARA_TEST_ON_STOP": look})

    assert result.returncode == 0, result.stderr
    assert seen.read_text() == "base\n"
    stop = harness.calls.splitlines().index("systemctl stop fluctara")
    target = harness.app_dir / "fluctara-rs" / "target"
    before = [
        harness.position(f"uv python install {PRODUCTION_PYTHON}"),
        harness.position("uv venv"),
        harness.position("new pip download"),
        harness.position("new pip install --require-hashes"),
        harness.position(f"new pip install --no-deps -e . --quiet CWD={harness.staged}"),
        harness.position("new maturin develop"),
        harness.position("new fluctara ops sqlite-safety-gate"),
        harness.position("new python -c from fluctara.server"),
        stop,
        harness.position("new fluctara ops sqlite-backup --reason predeploy"),
        harness.position(f"new pip install --no-deps -e . --quiet CWD={harness.app_dir} OFFLINE=1"),
        harness.position("new alembic upgrade head"),
        harness.position("systemctl restart fluctara"),
    ]
    assert before == sorted(before)
    assert f"CWD={harness.staged}/fluctara-rs OFFLINE=0 TARGET={target}" in harness.calls
    assert "hatchling>=1.27 editables~=0.3" in harness.calls


def test_the_interpreter_lies_beside_the_application(tmp_path: Path) -> None:
    """The units hide /home from the service, so nothing it runs may lie there."""
    harness = MoveHarness(tmp_path)

    result = harness.move()

    assert result.returncode == 0, result.stderr
    installs = [line for line in harness.calls.splitlines() if line.startswith("uv ")]
    assert len(installs) == 2
    assert all(line.endswith(f"DIR={harness.app_dir.parent}/python") for line in installs)
    assert "--managed-python" in installs[1]


def test_a_move_keeps_what_the_way_back_needs(tmp_path: Path) -> None:
    """The old environment and the old tree stay, and the link names the new environment."""
    harness = MoveHarness(tmp_path)

    result = harness.move()

    assert result.returncode == 0, result.stderr
    assert harness.link.readlink() == NEW_ENVIRONMENT
    assert (harness.old_environment / "bin" / "maturin").exists()
    assert not (harness.new_environment / "build-tools").exists()
    assert harness.deployed_sha() == NEW_SHA
    assert (harness.app_dir / "README.md").read_text() == "release\n"
    assert (harness.previous / "README.md").read_text() == "base\n"
    assert (harness.previous / "DEPLOYED_SHA").read_text() == OLD_SHA + "\n"
    assert (harness.previous / ".environment").read_text() == f".venv-{OLD_PYTHON}\n"
    assert not (harness.previous / ".venv").exists()
    assert not (harness.previous / "fluctara-rs" / "target").exists()


def test_a_failed_build_can_be_repeated(tmp_path: Path) -> None:
    """A build that fails leaves the service alone; the next attempt starts afresh."""
    harness = MoveHarness(tmp_path)

    failed = harness.move({"FLUCTARA_TEST_NEW_FAIL": "maturin develop"})

    assert failed.returncode != 0
    assert "systemctl stop" not in harness.calls
    assert not harness.link.is_symlink()
    assert (harness.app_dir / "README.md").read_text() == "base\n"
    assert harness.deployed_sha() == OLD_SHA

    result = harness.move()

    assert result.returncode == 0, result.stderr
    assert harness.calls.count("uv venv --seed --clear") == 2
    assert harness.link.readlink() == NEW_ENVIRONMENT


def test_a_host_that_came_back_moves_again(tmp_path: Path) -> None:
    """After a rollback the link names the kept environment, which the next move leaves alone."""
    harness = MoveHarness(tmp_path)
    harness.name_environment(harness.old_environment.name)
    harness.new_environment.mkdir()

    result = harness.move()

    assert result.returncode == 0, result.stderr
    assert harness.link.readlink() == NEW_ENVIRONMENT
    assert (harness.old_environment / "bin" / "pip").exists()


def test_the_way_back_survives_a_failed_release_before_the_move(tmp_path: Path) -> None:
    """The copy of the last healthy release follows the environment that the move renames."""
    harness = MoveHarness(tmp_path)
    harness.previous.mkdir()
    (harness.previous / "DEPLOYED_SHA").write_text("c" * 40 + "\n")
    (harness.previous / ".environment").write_text(".venv\n")

    result = harness.move({"FLUCTARA_TEST_SERVED_RELEASE": NEW_SHA})

    assert result.returncode == 0, result.stderr
    assert (harness.previous / "DEPLOYED_SHA").read_text() == "c" * 40 + "\n"
    assert (harness.previous / ".environment").read_text() == f".venv-{OLD_PYTHON}\n"


def test_a_newer_patch_release_waits_for_the_request(tmp_path: Path) -> None:
    """The release installs on the present interpreter and says that a newer one is named."""
    harness = MoveHarness(tmp_path)

    result = harness.run(EARLIER_PATCH)

    assert result.returncode == 0, result.stderr
    assert harness.deployed_sha() == NEW_SHA
    assert not harness.link.is_symlink()
    assert "uv " not in harness.calls
    assert "Python: 3.14.0\n" in result.stdout
    assert NOTICE in result.stdout.splitlines()[-1]


def test_a_linked_environment_moves_to_a_newer_patch_release(tmp_path: Path) -> None:
    """The link names the new environment; the one it named before keeps its name."""
    harness = MoveHarness(tmp_path)
    before = harness.name_environment(".venv-3.14")

    result = harness.move(EARLIER_PATCH)

    assert result.returncode == 0, result.stderr
    assert harness.link.readlink() == NEW_ENVIRONMENT
    assert (before / "bin" / "maturin").exists()
    assert (harness.previous / ".environment").read_text() == ".venv-3.14\n"
    assert not (harness.app_dir / ".venv-3.14.0").exists()
    assert result.stdout.splitlines()[-1] == f"Python: {PRODUCTION_PYTHON}"


def test_the_same_release_can_be_run_again_with_the_move(tmp_path: Path) -> None:
    """After a release on the old interpreter the move needs no other commit."""
    harness = MoveHarness(tmp_path)
    kept = tmp_path / "staged-again"
    shutil.copytree(harness.staged, kept)
    manifest = harness.manifest.read_text()
    first = harness.run(EARLIER_PATCH)
    assert first.returncode == 0, first.stderr
    kept.rename(harness.staged)
    harness.manifest.write_text(manifest)

    result = harness.move(EARLIER_PATCH)

    assert result.returncode == 0, result.stderr
    assert harness.deployed_sha() == NEW_SHA
    assert harness.link.readlink() == NEW_ENVIRONMENT
    assert (harness.previous / "DEPLOYED_SHA").read_text() == NEW_SHA + "\n"
    assert (harness.previous / ".environment").read_text() == ".venv-3.14.0\n"


def test_a_request_on_the_named_version_moves_nothing(tmp_path: Path) -> None:
    """A host that runs the named interpreter already takes the release in place."""
    harness = MoveHarness(tmp_path)

    result = harness.run({"FLUCTARA_MOVE_PYTHON": "1"})

    assert result.returncode == 0, result.stderr
    assert not harness.link.is_symlink()
    assert "uv " not in harness.calls
    assert result.stdout.splitlines()[-1] == f"Python: {PRODUCTION_PYTHON}"


def test_a_kept_environment_is_not_overwritten(tmp_path: Path) -> None:
    """Something else under the name for the old environment stops the release at once."""
    harness = MoveHarness(tmp_path)
    harness.old_environment.mkdir()

    result = harness.move()

    assert result.returncode != 0
    assert f"{harness.old_environment} exists already" in result.stderr
    assert harness.calls == ""


def test_a_floor_other_than_the_production_python_refuses(tmp_path: Path) -> None:
    """The move installs one pinned interpreter; a release for another one is not built."""
    harness = MoveHarness(
        tmp_path, {"pyproject.toml": BUILD_SYSTEM + FLOOR.replace("3.14", "3.15")}
    )

    result = harness.move()

    assert result.returncode != 0
    assert "requires Python 3.15, but" in result.stderr
    assert harness.calls == ""


def test_unreadable_build_requirements_stop_before_the_pause(tmp_path: Path) -> None:
    """The offline install needs them while the service is down, so a gap shows before."""
    harness = MoveHarness(tmp_path, {"pyproject.toml": FLOOR})

    result = harness.move()

    assert result.returncode != 0
    assert "KeyError: 'build-system'" in result.stderr
    assert "systemctl stop" not in harness.calls


def test_a_failed_switch_says_what_is_down(tmp_path: Path) -> None:
    """The new release does not start when its install at the final place fails."""
    harness = MoveHarness(tmp_path)
    # Only the second editable install, after the stop, fails.
    fail = f"sed -i '2i [[ \"$PWD\" != {harness.app_dir} ]] || exit 1' "
    fail += f'"{harness.new_environment}/bin/pip"'

    result = harness.move({"FLUCTARA_TEST_ON_STOP": fail})

    assert result.returncode != 0
    assert "The release failed after fluctara was stopped" in result.stderr
    assert "systemctl restart" not in harness.calls
    assert harness.deployed_sha() == OLD_SHA
