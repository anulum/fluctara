<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Git hooks guide
-->

# Native Git attribution hooks

Run from the checkout root with Python 3.14 or newer. Installation copies only
`commit-msg` and `pre-push` into the hook directory Git actually uses:

```sh
.venv/bin/python tools/install_git_hooks.py --repo .
git rev-parse --path-format=absolute --git-path hooks
```

Run the installer while Git operations are quiescent, or under the repository
Git lease. It preserves `core.hooksPath`, post-commit/post-merge and every other
hook. Both destinations are checked before writing. A matching executable copy
is retained; foreign content, symlinks, an external shared hook directory or a
matching non-executable copy cause a refusal. Inspect and preserve the exact
collision before arranging an ownership-reviewed replacement. A concurrent
collision may leave the earlier owned hook installed; inspect both paths before
retrying. New files are published atomically without overwriting a destination.

Do not redirect `core.hooksPath` merely to enable these hooks: doing so can hide
existing coordination or other checks. Never set it to a relative path inside
`.git` such as `.git/hooks`: Git resolves a relative value against each worktree's
root, and in a linked worktree `.git` is a file, so that value names no directory
and no hook runs there. Left unset, Git uses the common directory's hooks in every
worktree; `git rev-parse --path-format=absolute --git-path hooks` run inside a
worktree shows the directory actually used. The wrappers use `python3` by default;
`FLUCTARA_HOOK_PYTHON` selects an existing compatible interpreter explicitly.

## Coordination hooks and seat identity

`post-commit` and `post-merge` are not installed from this directory: the
coordination tool writes them, and they release the coordination claims a commit
touched. They act as the seat recorded for the worktree that runs them, read from
the worktree's own configuration (`extensions.worktreeConfig` is on, so the shared
repository value is never used as a fallback):

```sh
git config --worktree synapse.identity        # the seat this worktree acts as
git config --worktree synapse.identity <seat> # set by the seat that works here
```

The canonical checkout records the project manager seat, which makes the landings
there. Every other seat works in its own worktree or clone, records its own seat
there, and releases by hand any claim its landing in the canonical checkout leaves
held. A worktree without a recorded seat releases nothing.

## Attribution contract

The message requires a subject and exactly one canonical authorship line plus
one bare, lowercase, neutral seat suffix of 4–32 letters/digits. Prohibited
attribution tokens and legacy co-authorship are refused. The two lines must be
the final non-empty lines; either order and intervening blank lines are accepted.
Use the actual seat suffix in place of the example:

```text
fix(audio): retain channel identity

Authored by Anulum Fortis & Arcane Sapience (protoscience@anulum.li)
Seat: a123
```

`commit-msg` reads the actual Git message file before a normal commit proceeds.
It validates message shape, not identity registration, owner authority, source
quality, staged headers, secrets or review. The normal commit gates still apply.

## Subject form

Beside the attribution, `commit-msg` holds a new subject to Conventional Commits:
`type(scope)!: description`, at most 100 characters, with no final full stop or
trailing whitespace. The type is one of `bench`, `build`, `chore`, `ci`, `docs`,
`feat`, `fix`, `perf`, `refactor`, `revert`, `style` or `test`; the scope and the
breaking-change mark are optional. Subjects Git writes itself (merges, reverts,
`fixup!`, `squash!` and `amend!`) pass unchanged. The form applies only to the
message being written: the pre-push audit checks attribution, and published
history keeps its original subjects.

## Outbound ancestry

`pre-push` reads every native four-field stdin record. Existing refs inspect all
commits reachable from the local tip but not the exact supplied remote object;
merge side parents are included. New refs inspect every commit that the `main` of
the receiving remote does not hold; the hook asks that remote during the push, and
no answer, or a `main` this clone does not have, holds the push. A remote without
`main` receives an inspection of the entire ancestry.
Unrelated cached remote refs never imply clearance. Local replacement refs and
legacy grafts cannot substitute stored messages or hide stored parents. Shallow
repositories are refused because their complete ancestry is unavailable. Each
unique commit is checked once across the complete update list. Deletions
introduce no commits.
Stored message whitespace is preserved during validation. A space or tab on an
attribution line is refused even at the end of the message; permitted trailing
blank lines remain valid. Only Git metadata fields are normalised for parsing.
SHA-1 and SHA-256 widths follow the actual repository. Annotated tags peel to
commit ancestry; non-commit objects, missing objects, malformed records and Git
walk failures are explicit review holds. Missing remote objects are not fetched.

This is a conservative publication review gate. Older and human commits without
current attribution also hold an outbound range for explicit review; the checker
does not infer their authorship or claim they violated a later agent rule.
Historical messages remain preserved. No date exemption, historical waiver or
history rewrite is performed, and a good child message cannot repair a bad
ancestor. A passing hook grants no permission to push or publish.

### Publishing a tag or a new branch

A tag on a published commit introduces no commit, although older commits below it
lack the current attribution. A cached remote ref is not proof of what the remote
holds, so the hook reads the remote's own `main` when the push starts:

```sh
git fetch origin
git push origin refs/tags/<tag>
```

A hook installed before 22 December 2026 does not pass the remote's address on and
still inspects the entire ancestry of a new ref. Install the current copy.

## Verify locally

The public CLI permits read-only message checks:

```sh
.venv/bin/python tools/check_commit_attribution.py message /path/to/message.txt
```

The dedicated tests use real temporary native Git objects, installed hooks and
normal commits. The only remote is a second repository in the same temporary
directory. Run them with the existing toolchain
and a fresh temporary directory on the working disk:

```sh
.venv/bin/python -m coverage run --rcfile=.githooks/coverage.ini -m pytest \
  tools/tests/test_commit_attribution.py tools/tests/test_git_hook_installation.py -q
.venv/bin/python -m coverage combine --rcfile=.githooks/coverage.ini
.venv/bin/python -m coverage report --rcfile=.githooks/coverage.ini
```

The configuration measures child processes as well as the test process, with a
100% statement/branch gate for the two owning Python modules. The existing static
analysis workflow executes these tests, strict typing and the same coverage gate.
