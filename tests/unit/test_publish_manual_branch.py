# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Publication of a release's manual, tested with real Git repositories
"""``tools/publish_manual_branch.sh`` adds one version and leaves the rest of the site alone.

Every case runs the script in a clone and pushes to a bare repository on disk.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "publish_manual_branch.sh"
AUTHORSHIP = "Authored by Anulum Fortis & Arcane Sapience (protoscience@anulum.li)"


class Release:
    """A bare remote with a published website, a clone and a built manual beside them."""

    def __init__(self, root: Path) -> None:
        """Publish a one-page website; no version of the manual exists yet."""
        self.remote = root / "remote.git"
        self.clone = root / "clone"
        self.built = root / "built"
        self.bundle = root / "previous.bundle"
        self.environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_AUTHOR_NAME": "Manual test",
            "GIT_AUTHOR_EMAIL": "manual@example.org",
            "GIT_COMMITTER_NAME": "Manual test",
            "GIT_COMMITTER_EMAIL": "manual@example.org",
        }
        website = root / "website"
        self.git("init", "-q", "--bare", "-b", "main", str(self.remote), cwd=root)
        self.git("init", "-q", "-b", "gh-pages", str(website), cwd=root)
        (website / "index.html").write_text("home", encoding="utf-8")
        self.git("add", ".", cwd=website)
        self.git("commit", "-q", "-m", "website", cwd=website)
        self.git("push", "-q", str(self.remote), "gh-pages", cwd=website)
        self.git("init", "-q", "-b", "main", str(self.clone), cwd=root)
        self.git("remote", "add", "origin", str(self.remote))
        self.git("commit", "-q", "--allow-empty", "-m", "source")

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

    def build(self, *versions: str, text: str = "") -> None:
        """Write the manual that a build of the last version leaves beside the older ones."""
        for name in (*versions, "latest"):
            page = self.built / "manual" / name / "index.html"
            page.parent.mkdir(parents=True, exist_ok=True)
            page.write_text(text or (versions[-1] if name == "latest" else name), encoding="utf-8")
        (self.built / "manual" / "index.html").write_text("redirect", encoding="utf-8")
        (self.built / "manual" / "versions.json").write_text(str(versions), encoding="utf-8")

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """Run the script in the clone."""
        return subprocess.run(
            ["bash", str(SCRIPT), *arguments],
            cwd=self.clone,
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def publish(self, version: str) -> subprocess.CompletedProcess[str]:
        """Publish one version of the built manual."""
        return self.run("publish", str(self.built), version)

    def published(self) -> dict[str, str]:
        """Return the files on the remote branch with their contents."""
        names = self.git("ls-tree", "-r", "--name-only", "gh-pages", cwd=self.remote).splitlines()
        return {name: self.git("show", f"gh-pages:{name}", cwd=self.remote) for name in names}

    def commits(self) -> int:
        """Return the number of commits on the remote branch."""
        return int(self.git("rev-list", "--count", "gh-pages", cwd=self.remote))


@pytest.fixture
def release(tmp_path: Path) -> Release:
    """Return a website without a manual."""
    return Release(tmp_path)


def test_the_first_version_joins_the_website(release: Release) -> None:
    """The home page stays and the manual appears beside it, in one commit on top."""
    release.build("0.4.0")
    done = release.publish("0.4.0")
    assert done.returncode == 0, done.stderr
    assert release.published() == {
        "index.html": "home",
        "manual/0.4.0/index.html": "0.4.0",
        "manual/index.html": "redirect",
        "manual/latest/index.html": "0.4.0",
        "manual/versions.json": "('0.4.0',)",
    }
    assert release.commits() == 2
    message = release.git("log", "-1", "--format=%B", "gh-pages", cwd=release.remote)
    assert message.splitlines()[0] == "docs(manual): publish 0.4.0"
    assert f"from commit {release.git('rev-parse', 'HEAD')}." in message
    assert message.splitlines()[-1] == AUTHORSHIP
    assert release.git("status", "--porcelain") == ""


def test_a_second_version_moves_latest_and_keeps_the_first(release: Release) -> None:
    """Readers of the older release keep their manual."""
    release.build("0.4.0")
    assert release.publish("0.4.0").returncode == 0
    release.build("0.4.0", "0.5.0")
    done = release.publish("0.5.0")
    assert done.returncode == 0, done.stderr
    published = release.published()
    assert published["manual/0.4.0/index.html"] == "0.4.0"
    assert published["manual/0.5.0/index.html"] == "0.5.0"
    assert published["manual/latest/index.html"] == "0.5.0"
    assert published["index.html"] == "home"


def test_a_published_version_is_final(release: Release) -> None:
    """A repeated run changes nothing, even when its build came out differently."""
    release.build("0.4.0")
    assert release.publish("0.4.0").returncode == 0
    release.build("0.4.0", text="another build")
    again = release.publish("0.4.0")
    assert again.returncode == 0
    assert again.stdout == "unchanged: version 0.4.0 is already published\n"
    assert release.commits() == 2


@pytest.mark.parametrize("change", ["lost", "rewritten"])
def test_an_older_version_must_come_through_unchanged(release: Release, change: str) -> None:
    """A build without the earlier versions, or with other content, is refused."""
    release.build("0.4.0")
    assert release.publish("0.4.0").returncode == 0
    page = release.built / "manual" / "0.4.0" / "index.html"
    release.build("0.5.0")
    if change == "lost":
        page.unlink()
    else:
        page.write_text("rewritten", encoding="utf-8")
    done = release.publish("0.5.0")
    assert done.returncode == 1
    assert "published version 0.4.0 would change or disappear" in done.stderr
    assert release.commits() == 2


@pytest.mark.parametrize("name", ["index.html", "versions.json", "latest/index.html"])
def test_an_incomplete_manual_is_not_published(release: Release, name: str) -> None:
    """An empty file of the manual's frame stops the publication."""
    release.build("0.4.0")
    (release.built / "manual" / name).write_text("", encoding="utf-8")
    done = release.publish("0.4.0")
    assert done.returncode == 1
    assert f"manual/{name} is missing or empty" in done.stderr
    assert release.commits() == 1


def test_the_published_versions_reach_the_next_build(release: Release) -> None:
    """The bundle holds manual/ alone on the branch that the versioned build reads."""
    first = release.run("previous", str(release.bundle))
    assert first.returncode == 0, first.stderr
    assert "no version of the manual is published yet" in first.stdout
    assert not release.bundle.exists()

    release.build("0.4.0")
    assert release.publish("0.4.0").returncode == 0
    done = release.run("previous", str(release.bundle))
    assert done.returncode == 0, done.stderr
    builder = release.clone.parent / "builder"
    release.git("init", "-q", str(builder), cwd=release.clone.parent)
    branch = "refs/heads/docs-versions"
    release.git("fetch", "-q", "--no-tags", str(release.bundle), f"{branch}:{branch}", cwd=builder)
    names = release.git("ls-tree", "-r", "--name-only", branch, cwd=builder).splitlines()
    assert names == [
        "manual/0.4.0/index.html",
        "manual/index.html",
        "manual/latest/index.html",
        "manual/versions.json",
    ]
    assert release.git("branch", "--list", "docs-versions") == ""


def test_a_remote_that_cannot_be_read_or_written_stops_the_run(release: Release) -> None:
    """A missing site branch and a refused push both fail."""
    release.build("0.4.0")
    hook = release.remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    assert release.publish("0.4.0").returncode != 0
    release.git("update-ref", "-d", "refs/heads/gh-pages", cwd=release.remote)
    done = release.publish("0.4.0")
    assert done.returncode == 1
    assert "the website is published first" in done.stderr


@pytest.mark.parametrize("arguments", [(), ("previous",), ("publish", "x"), ("remove", "0.4.0")])
def test_a_wrong_call_changes_nothing(release: Release, arguments: tuple[str, ...]) -> None:
    """Only the two documented forms are accepted."""
    done = release.run(*arguments)
    assert done.returncode == 2
    assert done.stderr.startswith("Usage:")
