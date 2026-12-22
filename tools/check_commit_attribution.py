# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native Git commit attribution gate
"""Check local messages and complete outbound Git ancestry without mutation.

A new message must also have a Conventional Commits subject (``check_subject``); that
form check applies to the message being written, never to published history.

Outbound rejection is a publication review hold, including historical or human
messages lacking current attribution. It does not diagnose past authorship or
policy violations, exempt history, fetch objects or rewrite messages. A new ref
introduces only what the remote's own ``main``, asked during the push, lacks.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

_AUTHORSHIP = "Authored by Anulum Fortis & Arcane Sapience (protoscience@anulum.li)"
#: Conventional Commits types a new subject may use.
SUBJECT_TYPES = (
    "bench",
    "build",
    "chore",
    "ci",
    "docs",
    "feat",
    "fix",
    "perf",
    "refactor",
    "revert",
    "style",
    "test",
)
#: Longest subject line accepted, as Conventional Commits tooling commonly sets.
SUBJECT_LIMIT = 100
_SUBJECT = re.compile(
    r"(?P<type>[a-z]+)(?:\((?P<scope>[a-z0-9][a-z0-9.,/_-]*)\))?!?: (?P<description>\S.*)"
)
#: Subjects Git writes itself: merges, reverts and the autosquash markers.
_GENERATED = ("Merge ", 'Revert "', "fixup! ", "squash! ", "amend! ")
# Prohibited attribution tokens, rather than contributor identities.
_SEAT_TOKENS = ("codex", "claude", "gemini", "openai", "gpt")


def check_message(message: str) -> None:
    """Require a subject and the final canonical attribution pair.

    Parameters
    ----------
    message : str
        Complete decoded message. The final two non-empty attribution lines
        may appear in either order, separated by blank lines.

    Raises
    ------
    ValueError
        Missing, duplicate, padded or noncanonical attribution, prohibited
        tokens, legacy co-authorship, absent subject, trailing content or NUL.
    """
    if "\0" in message:
        raise ValueError("commit message contains NUL")
    lines = message.splitlines()
    authors = [i for i, line in enumerate(lines) if line.strip().lower().startswith("authored by ")]
    seats = [i for i, line in enumerate(lines) if line.strip().lower().startswith("seat:")]
    if len(authors) != 1 or lines[authors[0]] != _AUTHORSHIP:
        raise ValueError("exactly one canonical authorship line is required")
    if len(seats) != 1 or re.fullmatch(r"Seat: [a-z0-9]{4,32}", lines[seats[0]]) is None:
        raise ValueError("exactly one bare neutral Seat suffix is required")
    if any(token in lines[seats[0]].lower() for token in _SEAT_TOKENS):
        raise ValueError("Seat contains a prohibited attribution token")
    if any(line.strip().lower().startswith("co-authored-by:") for line in lines):
        raise ValueError("legacy co-authorship is not current attribution")
    nonempty = [i for i, line in enumerate(lines) if line.strip()]
    if len(nonempty) < 3 or set(nonempty[-2:]) != {authors[0], seats[0]}:
        raise ValueError("a subject must precede the final adjacent attribution pair")


def check_subject(message: str) -> None:
    """Require a Conventional Commits subject on a new message.

    Parameters
    ----------
    message : str
        Complete decoded message. The subject is its first non-empty line that is
        not a Git comment; subjects Git generates (merges, reverts, autosquash
        markers) pass unchanged.

    Raises
    ------
    ValueError
        No subject, a subject longer than ``SUBJECT_LIMIT``, one not of the form
        ``type(scope)!: description``, a type outside ``SUBJECT_TYPES``, or a
        description with trailing whitespace or a final full stop.
    """
    subject = next(
        (line for line in message.splitlines() if line.strip() and not line.startswith("#")), ""
    )
    if not subject:
        raise ValueError("the message has no subject")
    if subject.startswith(_GENERATED):
        return
    if len(subject) > SUBJECT_LIMIT:
        raise ValueError(f"the subject is longer than {SUBJECT_LIMIT} characters")
    match = _SUBJECT.fullmatch(subject)
    if match is None:
        raise ValueError("the subject must read 'type(scope): description' (Conventional Commits)")
    if match["type"] not in SUBJECT_TYPES:
        raise ValueError(
            f"unknown commit type {match['type']!r}; use one of {', '.join(SUBJECT_TYPES)}"
        )
    if match["description"] != match["description"].rstrip() or subject.endswith("."):
        raise ValueError("the description must not end in whitespace or a full stop")


def _git(repo: Path, *args: str) -> str:
    """Read complete Git output without normalising stored message whitespace.

    Parameters
    ----------
    repo : pathlib.Path
        Repository containing the original objects.
    *args : str
        Native Git command and arguments. Replacement objects and grafts are
        disabled; each command has a thirty-second lifetime.

    Returns
    -------
    str
        Complete UTF-8 decoded stdout. Callers normalise metadata fields only;
        attribution checks receive original message whitespace.

    Raises
    ------
    subprocess.SubprocessError
        Git fails or exceeds the command lifetime.
    OSError
        Git cannot execute.
    UnicodeError
        Output cannot decode as UTF-8.
    """
    return subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=dict(os.environ, GIT_GRAFT_FILE=os.devnull),
        timeout=30,
    ).stdout


def _published_main(repo: Path, remote_url: str) -> list[str]:
    """Ask a remote for the commit its ``main`` holds at this moment.

    Parameters
    ----------
    repo : pathlib.Path
        Repository whose Git configuration applies to the connection.
    remote_url : str
        Address that Git hands to the hook for this push.

    Returns
    -------
    list of str
        The full commit ID, or nothing when the remote has no ``main`` yet.
    """
    answer = _git(repo, "ls-remote", "--", remote_url, "refs/heads/main")
    return [line.split("\t")[0] for line in answer.splitlines()]


def audit_updates(repo: Path, updates: str, remote_url: str | None = None) -> list[str]:
    """Check every unique commit introduced by native pre-push stdin.

    Parameters
    ----------
    repo : pathlib.Path
        Existing repository containing the non-deletion update objects.
    updates : str
        Four-field native records: local ref/object and remote ref/object.
        Empty input and deletion introduce no commits. A new ref audits its
        full ancestry; unrelated cached remote refs provide no exemption.
    remote_url : str or None
        Address of the remote that receives the push. A new ref then skips the
        commits that the ``main`` of this remote holds when it is asked. The
        remote's answer is used, never a local copy of it.

    Returns
    -------
    list of str
        Unique inspected full commit IDs, in revision-walk order.

    Raises
    ------
    ValueError
        Malformed record or attribution requiring publication review.
    subprocess.SubprocessError
        Missing objects, non-commit ancestry, failed Git walk or timeout, or a
        remote that gives no answer or holds a ``main`` absent from this clone.
    OSError
        Git cannot execute. No refs, index or worktree are mutated.
    """
    if _git(repo, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise ValueError("complete outbound ancestry requires a non-shallow repository")
    width = {"sha1": 40, "sha256": 64}[_git(repo, "rev-parse", "--show-object-format").strip()]
    zero = "0" * width
    checked: list[str] = []
    seen: set[str] = set()
    for record in updates.splitlines():
        fields = record.split()
        if len(fields) != 4:
            raise ValueError("pre-push record must contain exactly four fields")
        _, local, _, remote = fields
        pattern = rf"[0-9a-f]{{{width}}}"
        if re.fullmatch(pattern, local) is None or re.fullmatch(pattern, remote) is None:
            raise ValueError("pre-push objects must match the repository hash format")
        if local == zero:
            if remote == zero:
                raise ValueError("a deletion must identify an existing remote object")
            continue
        tip = _git(repo, "rev-parse", "--verify", "--end-of-options", local + "^{commit}").strip()
        exclusions: list[str] = []
        if remote != zero:
            base = _git(
                repo, "rev-parse", "--verify", "--end-of-options", remote + "^{commit}"
            ).strip()
            exclusions = ["--not", base]
        elif remote_url is not None:
            exclusions = ["--not", *_published_main(repo, remote_url)]
        for commit in _git(repo, "rev-list", tip, *exclusions, "--").splitlines():
            if commit in seen:
                continue
            try:
                check_message(_git(repo, "show", "--no-patch", "--format=%B", commit))
            except ValueError as error:
                raise ValueError(f"outbound commit {commit} requires review: {error}") from error
            seen.add(commit)
            checked.append(commit)
    return checked


def main(argv: Sequence[str] | None = None) -> int:
    """Run the read-only message or pre-push CLI.

    Parameters
    ----------
    argv : sequence of str or None
        Optional arguments excluding the executable; None reads process argv.

    Returns
    -------
    int
        Zero on acceptance, two on review hold. Argument errors also exit two.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path("."))
    modes = parser.add_subparsers(dest="mode", required=True)
    message = modes.add_parser("message", help="validate a commit message file")
    message.add_argument("path", type=Path)
    push = modes.add_parser("pre-push", help="inspect native Git stdin update records")
    push.add_argument("name", nargs="?", help="name of the remote, as Git passes it")
    push.add_argument("url", nargs="?", help="address of the remote, as Git passes it")
    args = parser.parse_args(argv)
    try:
        if args.mode == "message":
            text = args.path.read_text(encoding="utf-8")
            check_message(text)
            check_subject(text)
        else:
            updates = sys.stdin.buffer.read().decode("utf-8")
            commits = audit_updates(args.repo, updates, args.url)
            print(f"Validated {len(commits)} outbound commits")
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        print(f"Attribution review hold: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
