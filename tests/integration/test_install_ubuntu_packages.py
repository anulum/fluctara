# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Package installation on a hosted runner
"""Install a package with the real apt from two local archives into a directory of its own."""

from __future__ import annotations

import getpass
import hashlib
import os
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "install_ubuntu_packages.sh"
NAME = "fluctara-sample"


class Archive(SimpleHTTPRequestHandler):
    """Serve an archive and, when told so, send packages at about 20 kB/s."""

    slow = False
    packages: list[str]

    def do_GET(self) -> None:
        """Send the file whole, or a package in small pieces until the client leaves."""
        path = Path(self.translate_path(self.path))
        if path.suffix != ".deb":
            super().do_GET()
            return
        self.packages.append(path.name)
        content = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        size = 2_000 if self.slow else len(content)
        try:
            for start in range(0, len(content), size):
                self.wfile.write(content[start : start + size])
                if self.slow:
                    time.sleep(0.1)
        except ConnectionError:
            self.close_connection = True


@contextmanager
def _serving(directory: Path, *, slow: bool) -> Iterator[tuple[str, list[str]]]:
    """Yield the address of an archive and the packages that apt has asked it for."""
    asked: list[str] = []
    handler = type("Mirror", (Archive,), {"slow": slow, "packages": asked})
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(handler, directory=str(directory))
    ) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/", asked
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    """Build an archive with one real package that holds 400 kB of random bytes."""
    tree = tmp_path / "tree"
    (tree / "DEBIAN").mkdir(parents=True)
    (tree / "DEBIAN").chmod(0o755)
    (tree / "opt").mkdir()
    (tree / "opt" / "sample.bin").write_bytes(os.urandom(400_000))
    control = f"Package: {NAME}\nVersion: 1.0\nArchitecture: all\n"
    control += "Maintainer: Nobody <nobody@example.org>\nDescription: sample\n"
    (tree / "DEBIAN" / "control").write_text(control, encoding="utf-8")
    directory = tmp_path / "archive"
    directory.mkdir()
    package = directory / f"{NAME}_1.0_all.deb"
    subprocess.run(
        ["dpkg-deb", "--build", str(tree), str(package)], check=True, stdout=subprocess.DEVNULL
    )
    content = package.read_bytes()
    entry = f"Filename: ./{package.name}\nSize: {len(content)}\n"
    entry += f"SHA256: {hashlib.sha256(content).hexdigest()}\n"
    (directory / "Packages").write_text(control + entry, encoding="utf-8")
    return directory


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """Give apt and dpkg a system directory that belongs to this account."""
    root = tmp_path / "root"
    for name in (
        "etc/apt/sources.list.d",
        "etc/apt/preferences.d",
        "var/lib/apt/lists/partial",
        "var/lib/dpkg/updates",
        "var/lib/dpkg/info",
        "var/cache/apt/archives/partial",
        "var/log/apt",
    ):
        (root / name).mkdir(parents=True)
    (root / "var/lib/dpkg/status").touch()
    (root / "apt.conf").write_text(
        f'Dir "{root}/";\nDir::State::status "{root}/var/lib/dpkg/status";\n'
        f'APT::Sandbox::User "{getpass.getuser()}";\n'
        f'DPkg::Options {{ "--root={root}"; "--force-not-root"; "--force-bad-path"; }};\n',
        encoding="utf-8",
    )
    sources = root / "etc/apt/sources.list.d"
    mirrors = root / "etc/apt/apt-mirrors.txt"
    (sources / "ubuntu.list").write_text(f"deb [trusted=yes] mirror+file:{mirrors} ./\n")
    (sources / "microsoft.list").write_text(
        "deb https://packages.microsoft.com/ubuntu noble main\n"
    )
    return root


def _install(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run the script as a hosted job does, with apt pointed at the own directory."""
    return subprocess.run(
        ["bash", str(SCRIPT), *arguments],
        env={**os.environ, "APT_CONFIG": str(root / "apt.conf"), "LC_ALL": "C.UTF-8"},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("slow", [False, True], ids=["quick-mirror", "slow-mirror"])
def test_a_slow_first_mirror_is_left_after_the_limit(root: Path, archive: Path, slow: bool) -> None:
    """The package arrives from the second archive only when the first one is too slow."""
    mirrors = root / "etc/apt/apt-mirrors.txt"
    with _serving(archive, slow=slow) as first, _serving(archive, slow=False) as second:
        lines = [f"{first[0]}\tpriority:1\n", f"{second[0]}\tpriority:2\n"]
        mirrors.write_text("".join(lines), encoding="utf-8")
        result = _install(root, "--limit", "5", NAME)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (root / "opt/sample.bin").stat().st_size == 400_000
    assert first[1]
    assert bool(second[1]) is slow
    assert ("without the first mirror" in result.stderr) is slow
    assert mirrors.read_text(encoding="utf-8") == "".join(lines[slow:])
    assert [path.name for path in (root / "etc/apt/sources.list.d").iterdir()] == ["ubuntu.list"]


def test_an_unknown_package_fails_the_job(root: Path, archive: Path) -> None:
    """Nothing is installed, and the caller sees the failure."""
    with _serving(archive, slow=False) as (address, _):
        (root / "etc/apt/apt-mirrors.txt").write_text(f"{address}\n{address}\n", encoding="utf-8")
        result = _install(root, "fluctara-unknown")
    assert result.returncode != 0
    assert "fluctara-unknown" in result.stderr


def test_a_call_without_packages_is_refused(root: Path) -> None:
    """A call that names no package explains its use."""
    result = _install(root)
    assert result.returncode == 2
    assert result.stderr.startswith("usage: install_ubuntu_packages.sh")
