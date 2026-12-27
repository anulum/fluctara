# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real Git attribution CLI contracts
"""Exercise message files and actual native Git objects through the public CLI.

Fixture repositories have only their initial main branch. The one remote is a second
repository on the same disk. No history rewriting, fake Git, mocked subprocess or
private production call runs.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AUTHOR = "Authored by Anulum Fortis & Arcane Sapience (protoscience@anulum.li)"
GOOD = "fix(hooks): preserve native attribution\n\n" + AUTHOR + "\nSeat: a123\n"


def _run(args: list[str], cwd: Path, data: str = "") -> subprocess.CompletedProcess[str]:
    """Execute real tools with isolated Git configuration and native hook interpreter."""
    env = dict(os.environ)
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        FLUCTARA_HOOK_PYTHON=sys.executable,
    )
    return subprocess.run(
        args,
        cwd=cwd,
        env=env,
        input=data,
        text=True,
        capture_output=True,
        timeout=120,
    )


def _repo(tmp_path: Path, algorithm: str = "sha1") -> Path:
    """Create an initial-main checkout with exact reviewed wrappers and real tools."""
    repo = tmp_path / "native-checkout"
    repo.mkdir()
    result = _run(["git", "init", "--initial-branch=main", "--object-format=" + algorithm], repo)
    assert result.returncode == 0, result.stderr
    for key, value in [("user.name", "Miroslav Šotek"), ("user.email", "protoscience@anulum.li")]:
        assert _run(["git", "config", key, value], repo).returncode == 0
    (repo / "tools").symlink_to(ROOT / "tools", target_is_directory=True)
    (repo / ".githooks").mkdir()
    for name in ("commit-msg", "pre-push"):
        shutil.copy2(ROOT / ".githooks" / name, repo / ".githooks" / name)
    return repo


def _object(repo: Path, message: str = GOOD, parents: tuple[str, ...] = ()) -> str:
    """Create a real commit object from the repository README and explicit parents."""
    blob = _run(["git", "hash-object", "-w", "--stdin"], repo, (ROOT / "README.md").read_text())
    assert blob.returncode == 0
    tree = _run(["git", "mktree"], repo, "100644 blob " + blob.stdout.strip() + "\tREADME.md\n")
    assert tree.returncode == 0
    args = ["git", "commit-tree", tree.stdout.strip()]
    for parent in parents:
        args += ["-p", parent]
    commit = _run(args, repo, message)
    assert commit.returncode == 0, commit.stderr
    return commit.stdout.strip()


def _message(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    """Submit the complete message through the public native process CLI."""
    path = tmp_path / "message.txt"
    path.write_text(text)
    return _run(
        [sys.executable, str(ROOT / "tools/check_commit_attribution.py"), "message", str(path)],
        tmp_path,
    )


def _audit(repo: Path, updates: str, *remote: str) -> subprocess.CompletedProcess[str]:
    """Submit actual Git pre-push records, and a remote if given, through the public CLI."""
    return _run(
        [
            sys.executable,
            str(ROOT / "tools/check_commit_attribution.py"),
            "--repo",
            str(repo),
            "pre-push",
            *remote,
        ],
        repo,
        updates,
    )


def _record(tip: str, base: str | None = None) -> str:
    """Build a native update record using the actual object-format width."""
    return "HEAD " + tip + " refs/heads/main " + (base or "0" * len(tip)) + "\n"


def test_canonical_message_is_accepted(tmp_path: Path) -> None:
    """A complete current attribution pair permits the commit message."""
    assert _message(tmp_path, GOOD).returncode == 0


def test_reverse_pair_with_blank_lines_is_accepted(tmp_path: Path) -> None:
    """The original Seat-first convention remains adjacent among nonempty lines."""
    assert (
        _message(
            tmp_path, "fix(hooks): retain attribution\nSeat: rf01\n\n" + AUTHOR + "\n\n"
        ).returncode
        == 0
    )


def test_missing_authorship_refuses_message(tmp_path: Path) -> None:
    """A Seat alone does not identify the canonical authorship contract."""
    assert _message(tmp_path, "fix(hooks): missing attribution\nSeat: a123\n").returncode == 2


def test_wrong_authorship_refuses_message(tmp_path: Path) -> None:
    """A lookalike authorship sentence cannot satisfy the exact required line."""
    assert (
        _message(tmp_path, GOOD.replace(AUTHOR, "Authored by another contributor")).returncode == 2
    )


def test_padded_authorship_refuses_message(tmp_path: Path) -> None:
    """Whitespace cannot hide a second noncanonical attribution line."""
    assert _message(tmp_path, GOOD.replace(AUTHOR, " " + AUTHOR)).returncode == 2


def test_duplicate_authorship_refuses_message(tmp_path: Path) -> None:
    """Repeating the exact sentence fails its single-line cardinality."""
    assert _message(tmp_path, GOOD + AUTHOR + "\n").returncode == 2


def test_missing_seat_refuses_message(tmp_path: Path) -> None:
    """Authorship alone cannot identify the agent's neutral seat."""
    assert _message(tmp_path, GOOD.replace("Seat: a123\n", "")).returncode == 2


def test_duplicate_seat_refuses_message(tmp_path: Path) -> None:
    """Two seat rows refuse even when both suffixes are individually valid."""
    assert _message(tmp_path, GOOD + "Seat: b456\n").returncode == 2


def test_malformed_seat_refuses_message(tmp_path: Path) -> None:
    """A prefixed or punctuated identity is not a bare neutral suffix."""
    assert _message(tmp_path, GOOD.replace("a123", "runtime-a123")).returncode == 2


def test_bare_prohibited_token_refuses_message(tmp_path: Path) -> None:
    """Removing punctuation cannot turn a prohibited attribution token into a seat."""
    assert _message(tmp_path, GOOD.replace("a123", "gpt1234")).returncode == 2


def test_legacy_coauthorship_refuses_message(tmp_path: Path) -> None:
    """An obsolete co-author line cannot accompany the current attribution."""
    assert (
        _message(
            tmp_path, GOOD.replace(AUTHOR, "Co-Authored-By: Arcane Sapience\n" + AUTHOR)
        ).returncode
        == 2
    )


def test_attribution_without_subject_refuses_message(tmp_path: Path) -> None:
    """Two attribution lines alone are not a complete commit message."""
    assert _message(tmp_path, AUTHOR + "\nSeat: a123\n").returncode == 2


def test_content_after_attribution_refuses_message(tmp_path: Path) -> None:
    """The pair must end the message instead of appearing somewhere in its body."""
    assert _message(tmp_path, GOOD + "additional body\n").returncode == 2


def test_nul_refuses_message(tmp_path: Path) -> None:
    """Embedded NUL cannot truncate the message interpreted by another tool."""
    assert _message(tmp_path, GOOD + "\0").returncode == 2


def test_invalid_utf8_refuses_message(tmp_path: Path) -> None:
    """A message that cannot decode fails the same public CLI boundary."""
    path = tmp_path / "message.txt"
    path.write_bytes(b"\xff")
    assert (
        _run(
            [sys.executable, str(ROOT / "tools/check_commit_attribution.py"), "message", str(path)],
            tmp_path,
        ).returncode
        == 2
    )


def test_missing_message_file_refuses(tmp_path: Path) -> None:
    """An absent Git message file cannot become a successful validation."""
    assert (
        _run(
            [
                sys.executable,
                str(ROOT / "tools/check_commit_attribution.py"),
                "message",
                str(tmp_path / "absent"),
            ],
            tmp_path,
        ).returncode
        == 2
    )


def test_new_ref_audits_actual_commit(tmp_path: Path) -> None:
    """A native new-ref record enumerates and validates its complete ancestry."""
    repo = _repo(tmp_path)
    result = _audit(repo, _record(_object(repo)))
    assert result.returncode == 0, result.stderr
    assert "Validated 1 outbound commits" in result.stdout


def test_existing_ref_excludes_only_its_actual_base(tmp_path: Path) -> None:
    """Already present legacy base messages do not contaminate the actual new range."""
    repo = _repo(tmp_path)
    base = _object(repo, "historical base\n")
    tip = _object(repo, parents=(base,))
    result = _audit(repo, _record(tip, base))
    assert result.returncode == 0, result.stderr
    assert "Validated 1 outbound commits" in result.stdout


def test_new_ref_does_not_borrow_cached_remote_clearance(tmp_path: Path) -> None:
    """A bad ancestor still holds publication when another cached remote contains it."""
    repo = _repo(tmp_path)
    base = _object(repo, "unattributed historical commit\n")
    assert _run(["git", "update-ref", "refs/remotes/other/main", base], repo).returncode == 0
    result = _audit(repo, _record(_object(repo, parents=(base,))))
    assert result.returncode == 2
    assert base in result.stderr


def _remote(repo: Path) -> Path:
    """Create an empty bare repository beside the checkout and name it origin."""
    remote = repo.parent / "remote.git"
    for args in (
        ["git", "init", "--bare", "--initial-branch=main", str(remote)],
        ["git", "remote", "add", "origin", str(remote)],
        ["git", "-C", str(remote), "config", "user.name", "Miroslav Šotek"],
        ["git", "-C", str(remote), "config", "user.email", "protoscience@anulum.li"],
    ):
        assert _run(args, repo).returncode == 0
    return remote


def _published(tmp_path: Path) -> tuple[Path, Path, str]:
    """Return a checkout, its remote and the old commit that the remote's main holds."""
    repo = _repo(tmp_path)
    remote = _remote(repo)
    old = _object(repo, "historical commit without attribution\n")
    assert _run(["git", "push", "origin", old + ":refs/heads/main"], repo).returncode == 0
    shutil.copy2(repo / ".githooks/pre-push", repo / ".git/hooks/pre-push")
    return repo, remote, old


def test_a_tag_on_a_published_commit_is_pushed_through_the_hook(tmp_path: Path) -> None:
    """The remote already holds the whole ancestry, so the tag introduces no commit."""
    repo, remote, old = _published(tmp_path)
    assert _run(["git", "tag", "-a", "v1", old, "-m", "Release"], repo).returncode == 0
    pushed = _run(["git", "push", "origin", "refs/tags/v1"], repo)
    assert pushed.returncode == 0, pushed.stderr
    assert "Validated 0 outbound commits" in pushed.stdout + pushed.stderr
    held = _run(["git", "rev-parse", "refs/tags/v1^{commit}"], remote)
    assert held.stdout.strip() == old


def test_a_tag_on_an_unpublished_commit_is_held_by_the_hook(tmp_path: Path) -> None:
    """What the remote's main lacks is still inspected, whatever a cached ref says."""
    repo, remote, old = _published(tmp_path)
    new = _object(repo, "unpublished commit without attribution\n", (old,))
    assert _run(["git", "update-ref", "refs/remotes/origin/main", new], repo).returncode == 0
    assert _run(["git", "tag", "v2", new], repo).returncode == 0
    pushed = _run(["git", "push", "origin", "refs/tags/v2"], repo)
    assert pushed.returncode != 0
    assert new in pushed.stderr and old not in pushed.stderr
    assert _run(["git", "tag", "--list"], remote).stdout == ""


def test_a_new_ref_for_an_empty_remote_is_audited_in_full(tmp_path: Path) -> None:
    """A remote without main clears nothing."""
    repo, remote, old = _published(tmp_path)
    assert _run(["git", "update-ref", "-d", "refs/heads/main"], remote).returncode == 0
    pushed = _run(["git", "push", "origin", old + ":refs/heads/main"], repo)
    assert pushed.returncode != 0
    assert old in pushed.stderr


@pytest.mark.parametrize("gone", [True, False], ids=["no-answer", "unknown-main"])
def test_a_new_ref_is_held_when_the_remote_main_cannot_be_compared(
    tmp_path: Path, gone: bool
) -> None:
    """A silent remote, or a main this clone does not have, is no clearance."""
    repo, remote, old = _published(tmp_path)
    if gone:
        remote.rename(tmp_path / "moved.git")
    else:
        other = _object(remote, "commit made elsewhere\n", (old,))
        assert _run(["git", "update-ref", "refs/heads/main", other], remote).returncode == 0
    result = _audit(repo, _record(old), "origin", str(remote))
    assert result.returncode == 2
    assert "Attribution review hold" in result.stderr


def test_merge_second_parent_is_audited(tmp_path: Path) -> None:
    """The revision walk inspects a merge's bad side parent, not only first-parent history."""
    repo = _repo(tmp_path)
    base = _object(repo)
    side = _object(repo, "missing current attribution\n", (base,))
    merge = _object(repo, GOOD.replace("preserve", "merge"), (base, side))
    assert _audit(repo, _record(merge, base)).returncode == 2


def test_repeated_commit_across_updates_is_checked_once(tmp_path: Path) -> None:
    """Two native ref records sharing ancestry cannot inflate the inspected count."""
    repo = _repo(tmp_path)
    tip = _object(repo)
    result = _audit(repo, _record(tip) + _record(tip))
    assert result.returncode == 0, result.stderr
    assert "Validated 1 outbound commits" in result.stdout


def test_unchanged_ref_introduces_no_commits(tmp_path: Path) -> None:
    """An identical base/tip returns an honest zero-commit walk."""
    repo = _repo(tmp_path)
    tip = _object(repo)
    assert "Validated 0 outbound commits" in _audit(repo, _record(tip, tip)).stdout


def test_deletion_requires_no_local_object(tmp_path: Path) -> None:
    """A deletion adds nothing even when the remote object is unavailable locally."""
    repo = _repo(tmp_path)
    assert _audit(repo, _record("0" * 40, "f" * 40)).returncode == 0


def test_double_zero_record_refuses(tmp_path: Path) -> None:
    """An impossible deletion of an absent ref fails protocol validation."""
    repo = _repo(tmp_path)
    assert _audit(repo, _record("0" * 40)).returncode == 2


def test_empty_stdin_introduces_no_commits(tmp_path: Path) -> None:
    """An empty update list is accepted only with a real repository context."""
    assert _audit(_repo(tmp_path), "").returncode == 0


def test_malformed_record_refuses(tmp_path: Path) -> None:
    """A truncated record cannot suppress an outbound object walk."""
    assert _audit(_repo(tmp_path), "HEAD incomplete refs/heads/main\n").returncode == 2


def test_invalid_local_object_syntax_refuses(tmp_path: Path) -> None:
    """Revision-option text cannot be interpreted as a local object operand."""
    assert _audit(_repo(tmp_path), _record("--all", "0" * 40)).returncode == 2


def test_invalid_remote_object_syntax_refuses(tmp_path: Path) -> None:
    """Both object fields, including an excluded base, require full native hashes."""
    repo = _repo(tmp_path)
    assert _audit(repo, _record(_object(repo), "--all")).returncode == 2


def test_unavailable_local_object_refuses(tmp_path: Path) -> None:
    """Git's failed object resolution remains a hold instead of an empty successful walk."""
    assert _audit(_repo(tmp_path), _record("f" * 40)).returncode == 2


def test_unavailable_remote_base_refuses(tmp_path: Path) -> None:
    """Missing remote ancestry requires explicit recovery, without an automatic fetch."""
    repo = _repo(tmp_path)
    assert _audit(repo, _record(_object(repo), "f" * 40)).returncode == 2


def test_annotated_tag_peels_to_commit_ancestry(tmp_path: Path) -> None:
    """Native annotated tags are audited through their commit target."""
    repo = _repo(tmp_path)
    tip = _object(repo)
    assert (
        _run(["git", "tag", "-a", "reviewed", tip, "-m", "Reviewed object"], repo).returncode == 0
    )
    tag = _run(["git", "rev-parse", "refs/tags/reviewed"], repo).stdout.strip()
    assert _audit(repo, _record(tag)).returncode == 0


def test_noncommit_object_refuses(tmp_path: Path) -> None:
    """A real blob cannot borrow commit attribution from an unrelated ref."""
    repo = _repo(tmp_path)
    blob = _run(["git", "hash-object", "-w", "--stdin"], repo, "noncommit payload\n").stdout.strip()
    assert _audit(repo, _record(blob)).returncode == 2


def test_sha256_repository_uses_native_record_width(tmp_path: Path) -> None:
    """The same production CLI validates actual SHA-256 commit objects."""
    repo = _repo(tmp_path, "sha256")
    tip = _object(repo)
    assert len(tip) == 64
    assert _audit(repo, _record(tip)).returncode == 0


def test_sha256_repository_rejects_sha1_zero_record(tmp_path: Path) -> None:
    """A different hash algorithm cannot turn an update into a deletion."""
    assert _audit(_repo(tmp_path, "sha256"), _record("0" * 40, "f" * 40)).returncode == 2


def test_absent_repository_refuses_even_empty_input(tmp_path: Path) -> None:
    """Repository inspection failures are not successful no-op validation."""
    assert _audit(tmp_path, "").returncode == 2


def test_public_api_reports_actual_inspected_objects(tmp_path: Path) -> None:
    """Library callers obtain the same checked IDs without invoking a process entry point."""
    from tools.check_commit_attribution import audit_updates, check_message

    repo = _repo(tmp_path)
    tip = _object(repo)
    check_message(GOOD)
    assert audit_updates(repo, _record(tip)) == [tip]


def test_replace_ref_cannot_substitute_message_attribution(tmp_path: Path) -> None:
    """Native replacement refs cannot lend a good message to an outbound bad object."""
    repo = _repo(tmp_path)
    bad = _object(repo, "unattributed original\n")
    replacement = _object(repo)
    assert _run(["git", "replace", bad, replacement], repo).returncode == 0
    assert (
        _run(["git", "show", "--no-patch", "--format=%B", bad], repo).stdout.strip() == GOOD.strip()
    )
    result = _audit(repo, _record(bad))
    assert result.returncode == 2
    assert bad in result.stderr


def test_legacy_graft_cannot_hide_an_unattributed_parent(tmp_path: Path) -> None:
    """The gate walks stored parents even when a native local graft truncates them."""
    repo = _repo(tmp_path)
    bad = _object(repo, "unattributed original\n")
    tip = _object(repo, parents=(bad,))
    (repo / ".git/info/grafts").write_text(tip + "\n")
    result = _audit(repo, _record(tip))
    assert result.returncode == 2
    assert bad in result.stderr


def test_shallow_metadata_refuses_incomplete_ancestry(tmp_path: Path) -> None:
    """A real Git shallow boundary cannot silently turn ancestry into a qualified range."""
    repo = _repo(tmp_path)
    bad = _object(repo, "unattributed original\n")
    tip = _object(repo, parents=(bad,))
    (repo / ".git/shallow").write_text(tip + "\n")
    assert _run(["git", "rev-parse", "--is-shallow-repository"], repo).stdout.strip() == "true"
    assert _audit(repo, _record(tip)).returncode == 2


def test_failed_walk_refuses_after_successful_tip_resolution(tmp_path: Path) -> None:
    """A genuinely unavailable parent makes rev-list fail after the tip has resolved."""
    repo = _repo(tmp_path)
    parent = _object(repo)
    tip = _object(repo, GOOD.replace("preserve", "walk"), (parent,))
    stored = repo / ".git/objects" / parent[:2] / parent[2:]
    original = stored.read_bytes()
    stored.unlink()
    try:
        assert _run(["git", "rev-parse", "--verify", tip + "^{commit}"], repo).returncode == 0
        result = _audit(repo, _record(tip))
        assert result.returncode == 2
        assert "rev-list" in result.stderr
    finally:
        stored.write_bytes(original)


def test_outbound_final_seat_padding_refuses_original_message(tmp_path: Path) -> None:
    """Trailing Seat spaces remain invalid in the stored outbound commit."""
    repo = _repo(tmp_path)
    message = GOOD.replace("Seat: a123\n", "Seat: a123 \n")
    tip = _object(repo, message)
    stored = _run(["git", "cat-file", "commit", tip], repo)
    assert stored.returncode == 0
    assert stored.stdout.split("\n\n", 1)[1] == message
    assert _message(tmp_path, message).returncode == 2
    result = _audit(repo, _record(tip))
    assert result.returncode == 2
    assert tip in result.stderr


def test_outbound_final_authorship_padding_refuses_original_message(tmp_path: Path) -> None:
    """A Seat-first message retains its prohibited final authorship tab."""
    repo = _repo(tmp_path)
    message = "fix(hooks): retain original text\n\nSeat: a123\n" + AUTHOR + "\t\n"
    tip = _object(repo, message)
    stored = _run(["git", "cat-file", "commit", tip], repo)
    assert stored.returncode == 0
    assert stored.stdout.split("\n\n", 1)[1] == message
    assert _message(tmp_path, message).returncode == 2
    result = _audit(repo, _record(tip))
    assert result.returncode == 2
    assert tip in result.stderr


def test_sha256_outbound_padding_refuses_original_message(tmp_path: Path) -> None:
    """SHA-256 metadata parsing preserves the final message line's padding."""
    repo = _repo(tmp_path, "sha256")
    message = GOOD.replace("Seat: a123\n", "Seat: a123\t\n")
    tip = _object(repo, message)
    stored = _run(["git", "cat-file", "commit", tip], repo)
    assert stored.returncode == 0
    assert stored.stdout.split("\n\n", 1)[1] == message
    result = _audit(repo, _record(tip))
    assert result.returncode == 2
    assert tip in result.stderr


def test_outbound_trailing_blank_lines_preserve_valid_attribution(tmp_path: Path) -> None:
    """Permitted blank lines remain distinct from padding an attribution line."""
    repo = _repo(tmp_path)
    message = GOOD + "\n \t\n\n"
    tip = _object(repo, message)
    stored = _run(["git", "cat-file", "commit", tip], repo)
    assert stored.returncode == 0
    assert stored.stdout.split("\n\n", 1)[1] == message
    assert _message(tmp_path, message).returncode == 0
    result = _audit(repo, _record(tip))
    assert result.returncode == 0, result.stderr
    assert "Validated 1 outbound commits" in result.stdout


ATTRIBUTION = "\n\nSeat: a123\n" + AUTHOR + "\n"


@pytest.mark.parametrize(
    "subject",
    [
        "feat!: drop the legacy route",
        "docs(privacy,billing): document the stores",
        "revert: undo the cache change",
        "Merge branch 'release' into main",
        'Revert "fix(hooks): retain attribution"',
        "fixup! fix(hooks): retain attribution",
    ],
)
def test_conventional_and_git_generated_subjects_pass(tmp_path: Path, subject: str) -> None:
    """Conventional subjects, with a scope or a breaking mark, and Git's own subjects pass."""
    assert _message(tmp_path, subject + ATTRIBUTION).returncode == 0


def test_git_comment_lines_are_not_the_subject(tmp_path: Path) -> None:
    """Comment lines Git strips are skipped when the subject is found."""
    assert (
        _message(
            tmp_path, "# Please enter the message\nfix(hooks): skip comments" + ATTRIBUTION
        ).returncode
        == 0
    )


@pytest.mark.parametrize(
    ("subject", "reason"),
    [
        ("Harden the hook installer", "Conventional Commits"),
        ("feature(hooks): add the subject check", "unknown commit type 'feature'"),
        ("fix(hooks): end with a full stop.", "full stop"),
        ("fix(hooks): end with a space ", "whitespace"),
        ("fix: " + "x" * 100, "longer than 100"),
    ],
)
def test_nonconforming_new_subjects_are_held(tmp_path: Path, subject: str, reason: str) -> None:
    """A new subject outside the form is a review hold that says why."""
    result = _message(tmp_path, subject + ATTRIBUTION)
    assert result.returncode == 2
    assert reason in result.stderr


def test_a_message_without_a_subject_has_no_form(tmp_path: Path) -> None:
    """The form check refuses a message with nothing but comments and blank lines."""
    from tools.check_commit_attribution import check_subject

    with pytest.raises(ValueError, match="no subject"):
        check_subject("# only a comment\n\n")


def test_published_history_is_not_held_to_the_subject_form(tmp_path: Path) -> None:
    """The pre-push audit checks attribution only; an older free-form subject still passes."""
    repo = _repo(tmp_path)
    tip = _object(repo, "Harden the hook installer" + ATTRIBUTION)
    result = _audit(repo, _record(tip))
    assert result.returncode == 0, result.stderr
