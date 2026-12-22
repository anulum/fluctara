# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Publication of the website on its own branch
"""``tools/publish_site_branch.sh`` replaces the site and keeps the versioned manual.

Every case runs the script in a clone and pushes to a bare repository on disk.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "publish_site_branch.sh"
AUTHORSHIP = "Authored by Anulum Fortis & Arcane Sapience (protoscience@anulum.li)"
REQUIRED = ("index.html", "404.html", "CNAME", "robots.txt", ".well-known/tdmrep.json")


class Site:
    """A bare remote, a clone with one commit and a built site beside them."""

    def __init__(self, root: Path) -> None:
        """Create the repositories and the smallest site the script accepts."""
        self.remote = root / "remote.git"
        self.clone = root / "clone"
        self.built = root / "built"
        self.environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_AUTHOR_NAME": "Site test",
            "GIT_AUTHOR_EMAIL": "site@example.org",
            "GIT_COMMITTER_NAME": "Site test",
            "GIT_COMMITTER_EMAIL": "site@example.org",
        }
        self.git("init", "-q", "--bare", "-b", "main", str(self.remote), cwd=root)
        self.git("clone", "-q", str(self.remote), str(self.clone), cwd=root)
        self.git("switch", "-q", "-c", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "source")
        self.write({name: f"{name}\n" for name in REQUIRED})

    def git(self, *arguments: str, cwd: Path | None = None) -> str:
        """Run a Git command that must succeed and return its output."""
        done = subprocess.run(
            ["git", *arguments],
            cwd=cwd or self.clone,
            env=self.environment,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def write(self, files: dict[str, str]) -> None:
        """Write files of the built site."""
        for name, text in files.items():
            path = self.built / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def publish(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """Run the script on the built site, or with the given arguments."""
        return subprocess.run(
            ["bash", str(SCRIPT), *(arguments or (str(self.built),))],
            cwd=self.clone,
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def published(self) -> dict[str, str]:
        """Return the files on the remote branch with their contents."""
        names = self.git("ls-tree", "-r", "--name-only", "gh-pages", cwd=self.remote).splitlines()
        return {name: self.git("show", f"gh-pages:{name}", cwd=self.remote) for name in names}

    def commits(self) -> int:
        """Return the number of commits on the remote branch."""
        return int(self.git("rev-list", "--count", "gh-pages", cwd=self.remote))


@pytest.fixture
def site(tmp_path: Path) -> Site:
    """Return a site that was never published."""
    return Site(tmp_path)


def test_the_first_publication_creates_the_branch(site: Site) -> None:
    """The branch holds exactly the site and the marker that switches Jekyll off."""
    done = site.publish()
    assert done.returncode == 0, done.stderr
    assert site.published() == {name: name for name in REQUIRED} | {".nojekyll": ""}
    assert site.commits() == 1
    source = site.git("rev-parse", "HEAD")
    message = site.git("log", "-1", "--format=%B", "gh-pages", cwd=site.remote)
    assert f"from commit {source}." in message
    assert message.splitlines()[-1] == AUTHORSHIP
    assert site.git("status", "--porcelain") == ""


def test_a_new_site_replaces_the_old_one_and_keeps_the_manual(site: Site) -> None:
    """Withdrawn pages disappear; the manual that a release added stays."""
    site.write({"old/index.html": "old"})
    assert site.publish().returncode == 0
    other = site.clone.parent / "release"
    site.git("clone", "-q", "-b", "gh-pages", str(site.remote), str(other))
    (other / "manual" / "0.4.0").mkdir(parents=True)
    (other / "manual" / "0.4.0" / "index.html").write_text("manual", encoding="utf-8")
    site.git("add", ".", cwd=other)
    site.git("commit", "-q", "-m", "manual", cwd=other)
    site.git("push", "-q", "origin", "gh-pages", cwd=other)

    (site.built / "old" / "index.html").unlink()
    site.write({"index.html": "new", "new/index.html": "page"})
    done = site.publish()
    assert done.returncode == 0, done.stderr
    published = site.published()
    assert published["index.html"] == "new"
    assert published["new/index.html"] == "page"
    assert published["manual/0.4.0/index.html"] == "manual"
    assert "old/index.html" not in published
    assert site.commits() == 3


def test_an_unchanged_site_makes_no_commit(site: Site) -> None:
    """A rerun of the workflow leaves the branch as it is."""
    assert site.publish().returncode == 0
    again = site.publish()
    assert again.returncode == 0
    assert again.stdout.startswith("unchanged")
    assert site.commits() == 1


@pytest.mark.parametrize("name", REQUIRED)
def test_an_incomplete_site_is_not_published(site: Site, name: str) -> None:
    """An empty or missing file of the site's frame stops the publication."""
    (site.built / name).write_text("", encoding="utf-8")
    done = site.publish()
    assert done.returncode == 1
    assert f"{name} is missing or empty" in done.stderr
    assert site.git("branch", "--list", "gh-pages", cwd=site.remote) == ""


def test_the_site_must_not_bring_a_manual(site: Site) -> None:
    """The versioned manual has one owner, so a site that holds one is refused."""
    site.write({"manual/index.html": "x"})
    done = site.publish()
    assert done.returncode == 1
    assert "belongs to the releases" in done.stderr


def test_a_remote_that_cannot_be_read_or_written_stops_the_run(site: Site) -> None:
    """An unreachable remote is not taken for a first publication, and a refused push fails."""
    hook = site.remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    assert site.publish().returncode != 0
    site.git("remote", "set-url", "origin", str(site.remote / "missing"))
    done = site.publish()
    assert done.returncode == 1
    assert "cannot read the branches" in done.stderr


def test_the_script_takes_one_existing_directory(site: Site) -> None:
    """A wrong call changes nothing."""
    assert site.publish("one", "two").returncode == 2
    assert site.publish(str(site.built / "missing")).returncode == 1
