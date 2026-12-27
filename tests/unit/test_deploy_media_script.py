# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Preview media publication script tests
"""Run ``operations/deploy_media.sh`` to its first remote call and check where it goes.

The script is copied into a scratch repository layout with one staged preview and
a matching manifest. ``ssh`` is replaced by a recorder that stops the run, so the
test sees the real host, key and target the script would use, and nothing is sent.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "operations" / "deploy_media.sh"
_ENV_NAMES = (
    "FLUCTARA_MEDIA_HOST",
    "FLUCTARA_SSH_KEY",
    "FLUCTARA_MEDIA_DIR",
    "FLUCTARA_MEDIA_ORIGIN",
)


def _layout(tmp_path: Path, *, digest_matches: bool = True) -> Path:
    """Create a repository layout holding the script, one preview and its manifest."""
    repo = tmp_path / "repo"
    (repo / "operations" / "media" / "preview").mkdir(parents=True)
    (repo / "operations" / "catalogue").mkdir(parents=True)
    shutil.copy2(SCRIPT, repo / "operations" / "deploy_media.sh")
    audio = b"ID3 preview bytes"
    (repo / "operations" / "media" / "preview" / "calm-main-30s.mp3").write_bytes(audio)
    digest = hashlib.sha256(audio if digest_matches else b"other").hexdigest()
    manifest = {"previews": [{"file": "media/preview/calm-main-30s.mp3", "sha256": digest}]}
    catalogue = repo / "operations" / "catalogue" / "offer_previews.json"
    catalogue.write_text(json.dumps(manifest), encoding="utf-8")
    return repo


def _run(
    tmp_path: Path, repo: Path, overrides: dict[str, str] | None = None
) -> tuple[int, list[str] | None, Path]:
    """Run the copied script with a recording ``ssh``; return status, first ssh argv and HOME."""
    bin_dir, home, calls = tmp_path / "bin", tmp_path / "home", tmp_path / "ssh-calls"
    bin_dir.mkdir()
    home.mkdir()
    recorder = bin_dir / "ssh"
    recorder.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{calls}'\nexit 7\n", encoding="utf-8")
    recorder.chmod(0o755)
    env = {key: value for key, value in os.environ.items() if key not in _ENV_NAMES}
    env.update({"PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}", "HOME": str(home)})
    env.update(overrides or {})
    result = subprocess.run(
        ["bash", str(repo / "operations" / "deploy_media.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    argv = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else None
    return result.returncode, argv, home


def test_defaults_publish_to_the_netcup_media_directory(tmp_path: Path) -> None:
    status, argv, home = _run(tmp_path, _layout(tmp_path))
    assert status == 7
    assert argv is not None
    assert argv[:2] == ["-i", str(home / ".ssh" / "anulum_netcup_vps1000_ed25519")]
    assert argv[6:] == ["root@62.83.128.131", "mkdir -p /opt/fluctara-media/preview"]


def test_host_key_and_directory_follow_their_overrides(tmp_path: Path) -> None:
    overrides = {
        "FLUCTARA_MEDIA_HOST": "media@staging.invalid",
        "FLUCTARA_SSH_KEY": "/keys/staging",
        "FLUCTARA_MEDIA_DIR": "/srv/staging/preview",
    }
    status, argv, _ = _run(tmp_path, _layout(tmp_path), overrides)
    assert status == 7
    assert argv is not None
    assert argv[:2] == ["-i", "/keys/staging"]
    assert argv[6:] == ["media@staging.invalid", "mkdir -p /srv/staging/preview"]


def test_a_digest_mismatch_stops_before_any_remote_call(tmp_path: Path) -> None:
    status, argv, _ = _run(tmp_path, _layout(tmp_path, digest_matches=False))
    assert status == 1
    assert argv is None


@pytest.mark.parametrize("retired", ["46.62.242.10", "id_ed25519_hetzner"])
def test_the_script_names_no_retired_host(retired: str) -> None:
    assert retired not in SCRIPT.read_text(encoding="utf-8")
