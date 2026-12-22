# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual native Git hook installation contracts
"""Install reviewed wrappers and execute them through normal native Git.

No remote push or fake Git implementation runs. Existing arbitrary post-hooks
are preserved and exercised; canonical Synapse byte custody is checked separately.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from tools.tests.test_commit_attribution import (
    GOOD,
    ROOT,
    _object,
    _record,
    _remote,
    _repo,
    _run,
)


def _install(repo: Path) -> subprocess.CompletedProcess[str]:
    """Run the production installer against the actual fixture checkout."""
    return _run(
        [sys.executable, str(ROOT / "tools/install_git_hooks.py"), "--repo", str(repo)], repo
    )


def test_native_installation_preserves_config_and_post_hooks(tmp_path: Path) -> None:
    """Both wrappers execute while the existing native post-commit remains active."""
    repo = _repo(tmp_path)
    remote = str(_remote(repo))
    config = repo / ".git/config"
    before = config.read_bytes()
    post = repo / ".git/hooks/post-commit"
    post.write_text("#!/bin/sh\nprintf 'retained' > post-hook-receipt\n")
    post.chmod(0o755)
    original = post.read_bytes()
    assert _install(repo).returncode == 0
    assert config.read_bytes() == before
    assert post.read_bytes() == original
    (repo / "README.md").write_text("Native hook integration fixture\n")
    assert _run(["git", "add", "README.md"], repo).returncode == 0
    message = repo / "message.txt"
    message.write_text(GOOD)
    result = _run(["git", "commit", "-F", str(message)], repo)
    assert result.returncode == 0, result.stderr
    assert (repo / "post-hook-receipt").read_text() == "retained"
    tip = _run(["git", "rev-parse", "HEAD"], repo).stdout.strip()
    hook = repo / ".git/hooks/pre-push"
    assert _run([str(hook), "origin", remote], repo, _record(tip)).returncode == 0
    bad = _object(repo, "missing attribution\n", (tip,))
    assert _run([str(hook), "origin", remote], repo, _record(bad, tip)).returncode == 2


def test_normal_git_commit_refuses_bad_message_without_advancing_head(tmp_path: Path) -> None:
    """Installed commit-msg prevents a normal bad commit and retains staged content."""
    repo = _repo(tmp_path)
    assert _install(repo).returncode == 0
    (repo / "README.md").write_text("Native commit refusal fixture\n")
    assert _run(["git", "add", "README.md"], repo).returncode == 0
    message = repo / "message.txt"
    message.write_text("fix(hooks): incomplete attribution\n")
    result = _run(["git", "commit", "-F", str(message)], repo)
    assert result.returncode != 0
    assert "Attribution review hold" in result.stderr
    assert _run(["git", "rev-parse", "--verify", "HEAD"], repo).returncode != 0
    assert "README.md" in _run(["git", "diff", "--cached", "--name-only"], repo).stdout


def test_installed_pre_push_refuses_original_final_seat_padding(tmp_path: Path) -> None:
    """The installed native wrapper rejects padding without mutating checkout state."""
    repo = _repo(tmp_path)
    assert _install(repo).returncode == 0
    message = GOOD.replace("Seat: a123\n", "Seat: a123 \n")
    tip = _object(repo, message)
    assert _run(["git", "cat-file", "commit", tip], repo).stdout.split("\n\n", 1)[1] == message
    before = _run(["git", "status", "--porcelain"], repo).stdout
    hook = str(repo / ".git/hooks/pre-push")
    result = _run([hook, "origin", str(_remote(repo))], repo, _record(tip))
    assert result.returncode == 2
    assert tip in result.stderr
    assert _run(["git", "status", "--porcelain"], repo).stdout == before
    assert _run(["git", "rev-parse", "--verify", "HEAD"], repo).returncode != 0


def test_matching_installation_is_idempotent(tmp_path: Path) -> None:
    """A repeat installation retains each already reviewed hook inode and bytes."""
    repo = _repo(tmp_path)
    assert _install(repo).returncode == 0
    paths = [repo / ".git/hooks" / name for name in ("commit-msg", "pre-push")]
    before = [(p.stat().st_ino, p.read_bytes(), p.stat().st_mode) for p in paths]
    assert _install(repo).returncode == 0
    assert before == [(p.stat().st_ino, p.read_bytes(), p.stat().st_mode) for p in paths]


def test_second_foreign_hook_refuses_before_first_is_written(tmp_path: Path) -> None:
    """Prechecking both destinations preserves a foreign pre-push and absent commit-msg."""
    repo = _repo(tmp_path)
    foreign = repo / ".git/hooks/pre-push"
    foreign.write_text("#!/bin/sh\nexit 7\n")
    assert _install(repo).returncode == 2
    assert foreign.read_text() == "#!/bin/sh\nexit 7\n"
    assert not (repo / ".git/hooks/commit-msg").exists()


def test_destination_directory_refuses_installation(tmp_path: Path) -> None:
    """A directory occupying a native hook path is preserved, not replaced."""
    repo = _repo(tmp_path)
    (repo / ".git/hooks/commit-msg").mkdir()
    assert _install(repo).returncode == 2


def test_destination_symlink_refuses_without_following_it(tmp_path: Path) -> None:
    """A dangling destination link is an ownership collision even when exists is false."""
    repo = _repo(tmp_path)
    target = repo / ".git/hooks/commit-msg"
    target.symlink_to(tmp_path / "absent-external-hook")
    assert _install(repo).returncode == 2
    assert target.is_symlink()


def test_missing_source_refuses_before_mutation(tmp_path: Path) -> None:
    """Both reviewed source wrappers must exist before any native hook is created."""
    repo = _repo(tmp_path)
    (repo / ".githooks/pre-push").unlink()
    assert _install(repo).returncode == 2
    assert not (repo / ".git/hooks/commit-msg").exists()


def test_symlink_source_refuses_installation(tmp_path: Path) -> None:
    """A source link cannot substitute another owner's wrapper during installation."""
    repo = _repo(tmp_path)
    source = repo / ".githooks/commit-msg"
    source.unlink()
    source.symlink_to(ROOT / ".githooks/commit-msg")
    assert _install(repo).returncode == 2


def test_nonexecutable_matching_destination_refuses(tmp_path: Path) -> None:
    """Matching bytes alone cannot claim that Git will execute an installed hook."""
    repo = _repo(tmp_path)
    target = repo / ".git/hooks/commit-msg"
    target.write_bytes((repo / ".githooks/commit-msg").read_bytes())
    target.chmod(0o644)
    assert _install(repo).returncode == 2
    assert not (repo / ".git/hooks/pre-push").exists()


def test_configured_local_hook_directory_is_respected(tmp_path: Path) -> None:
    """The installer resolves a configured checkout-local directory without changing config."""
    repo = _repo(tmp_path)
    assert _run(["git", "config", "core.hooksPath", "local-hooks"], repo).returncode == 0
    original = (repo / ".git/config").read_bytes()
    assert _install(repo).returncode == 0
    assert (repo / "local-hooks/commit-msg").is_file()
    assert (repo / ".git/config").read_bytes() == original


def test_configured_source_directory_is_already_installed(tmp_path: Path) -> None:
    """A clone explicitly using the tracked executable wrappers is already valid."""
    repo = _repo(tmp_path)
    assert _run(["git", "config", "core.hooksPath", ".githooks"], repo).returncode == 0
    assert _install(repo).returncode == 0


def test_external_shared_hook_directory_refuses(tmp_path: Path) -> None:
    """Repository maintenance does not grant writes into an external shared directory."""
    repo = _repo(tmp_path)
    outside = tmp_path / "shared-hooks"
    assert _run(["git", "config", "core.hooksPath", str(outside)], repo).returncode == 0
    assert _install(repo).returncode == 2
    assert not outside.exists()


def test_symlink_hook_directory_refuses(tmp_path: Path) -> None:
    """Even a local directory alias requires deliberate ownership resolution."""
    repo = _repo(tmp_path)
    (repo / "alias-hooks").symlink_to(repo / ".git/hooks", target_is_directory=True)
    assert _run(["git", "config", "core.hooksPath", "alias-hooks"], repo).returncode == 0
    assert _install(repo).returncode == 2


def test_absent_checkout_refuses_installation(tmp_path: Path) -> None:
    """Git checkout-resolution errors cannot produce an installed-success claim."""
    assert _install(tmp_path).returncode == 2


def test_public_installer_returns_actual_native_paths(tmp_path: Path) -> None:
    """Library callers receive existing executable native paths after real installation."""
    from tools.install_git_hooks import install_hooks

    repo = _repo(tmp_path)
    paths = install_hooks(repo)
    assert paths == [repo / ".git/hooks/commit-msg", repo / ".git/hooks/pre-push"]
    assert all(path.is_file() and path.stat().st_mode & 0o111 for path in paths)


def test_subdirectory_lookup_installs_into_the_actual_root_hooks(tmp_path: Path) -> None:
    """Relative Git metadata is resolved from the requested subdirectory, not the root."""
    repo = _repo(tmp_path)
    nested = repo / "docs"
    nested.mkdir()
    result = _install(nested)
    assert result.returncode == 0, result.stderr
    assert (repo / ".git/hooks/commit-msg").is_file()
    assert not (repo.parent / ".git").exists()
