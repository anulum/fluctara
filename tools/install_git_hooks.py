# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — No-clobber native Git hook installation
"""Install attribution wrappers without changing configuration or other hooks.

Run with Git operations quiescent or under the repository Git lease. New hooks
are published by atomic no-clobber links; concurrent collisions refuse rather
than overwrite, and require actual-path inspection before any retry.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path


def _git(repo: Path, *args: str) -> str:
    """Resolve native checkout metadata with checked status and bounded lifetime."""
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    ).stdout.strip()


def install_hooks(repo: Path) -> list[Path]:
    """Publish reviewed commit-msg and pre-push wrappers without clobbering.

    Parameters
    ----------
    repo : pathlib.Path
        Non-bare checkout containing the two tracked ``.githooks`` wrappers.
        Configured hooks must resolve inside the checkout or Git common
        directory. Matching executable destinations are retained unchanged.

    Returns
    -------
    list of pathlib.Path
        The two installed or already matching hook paths.

    Raises
    ------
    ValueError
        External directory, symlink, absent source, foreign collision or
        matching non-executable destination. Both paths are checked first.
    OSError
        Installation fails. Temporary files are removed. A concurrent collision
        may leave an earlier owned hook installed; inspect before retrying.
    subprocess.SubprocessError
        Checkout/configuration resolution fails or times out.
    """
    root = Path(_git(repo, "rev-parse", "--show-toplevel")).resolve()
    common = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    hooks = Path(_git(repo, "rev-parse", "--git-path", "hooks"))
    if not hooks.is_absolute():
        hooks = repo.resolve() / hooks
    if hooks.is_symlink():
        raise ValueError("hook directory must not be a symlink")
    hooks = hooks.resolve()
    if not (hooks.is_relative_to(root) or hooks.is_relative_to(common)):
        raise ValueError("refusing an external shared hook directory")
    prepared: list[tuple[Path, bytes, bool]] = []
    for name in ("commit-msg", "pre-push"):
        source = root / ".githooks" / name
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"reviewed hook source is absent or a symlink: {name}")
        data = source.read_bytes()
        target = hooks / name
        existed = target.exists()
        if target.is_symlink() or (
            existed and (not target.is_file() or target.read_bytes() != data)
        ):
            raise ValueError(f"existing hook requires ownership review: {target}")
        if existed and not os.access(target, os.X_OK):
            raise ValueError(f"matching installed hook is not executable: {target}")
        prepared.append((target, data, existed))
    hooks.mkdir(parents=True, exist_ok=True)
    for target, data, existed in prepared:
        if existed:
            continue
        descriptor, name = tempfile.mkstemp(prefix=".fluctara-hook-", dir=hooks)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
            temporary.chmod(0o755)
            os.link(temporary, target)
        finally:
            temporary.unlink()
    return [target for target, _, _ in prepared]


def main(argv: Sequence[str] | None = None) -> int:
    """Install wrappers into the actual configured hook directory.

    Parameters
    ----------
    argv : sequence of str or None
        Optional process arguments; defaults to argv and current checkout.

    Returns
    -------
    int
        Zero for successful/idempotent installation; two for refusal.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        for target in install_hooks(args.repo):
            print(f"Installed attribution hook: {target}")
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"Hook installation refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
