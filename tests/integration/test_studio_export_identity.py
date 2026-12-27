# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real Studio renderer presence and broken-install provenance
"""Measure actual renderer artifacts and refuse an unmeasurable installed namespace."""

import hashlib
import importlib
import json
import os
import shutil
import site
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import pytest

from fluctara.studio import export_identity
from fluctara.studio.export_identity import studio_renderer_identity


def test_current_native_and_codec_identity_names_actual_installed_artifacts() -> None:
    """Current ABI and actual FFmpeg hashes bind provenance without leaking storage paths."""
    codec = shutil.which("ffmpeg")
    assert codec is not None
    plain = studio_renderer_identity()
    compressed = studio_renderer_identity(ffmpeg=codec)
    binary = importlib.import_module("fluctara_engine.fluctara_engine")
    assert binary.__file__ is not None
    assert plain.toolchain["native"] == "studio-streams.v1"
    assert plain.source_sha256 == compressed.source_sha256
    assert plain.dependency_sha256 != compressed.dependency_sha256
    assert "ffmpeg" not in plain.toolchain
    version = subprocess.run([codec, "-version"], check=True, capture_output=True, timeout=300)
    assert compressed.toolchain["ffmpeg"] == version.stdout.decode().splitlines()[0][:256]
    artifacts = {"native": hashlib.sha256(Path(binary.__file__).read_bytes()).hexdigest()}
    dependencies = {"versions": plain.toolchain, "artifacts": artifacts}
    assert (
        plain.dependency_sha256
        == hashlib.sha256(json.dumps(dependencies, sort_keys=True).encode()).hexdigest()
    )
    assert str(Path(codec).parent) not in plain.model_dump_json()
    assert str(Path(binary.__file__).parent) not in compressed.model_dump_json()
    probe = shutil.which("ffprobe")
    assert probe is not None
    audiovisual = studio_renderer_identity(ffmpeg=codec, ffprobe=probe)
    assert audiovisual.renderer == "fluctara.studio-audiovisual-renderer.v1"
    assert audiovisual.source_sha256 != plain.source_sha256
    assert audiovisual.toolchain["ffprobe"].startswith("ffprobe version ")
    assert "scipy" in audiovisual.toolchain
    with pytest.raises(ValueError, match="both encoder and probe"):
        studio_renderer_identity(ffprobe=probe)
    with pytest.raises(OSError, match="version could not be verified"):
        studio_renderer_identity(ffmpeg=codec, ffprobe="/usr/bin/true")


@pytest.mark.parametrize("layout", ["absent", "namespace", "missing-abi"])
def test_genuine_native_absence_is_distinct_from_unmeasurable_installed_namespace(
    tmp_path: Path, layout: Literal["absent", "namespace", "missing-abi"]
) -> None:
    """Isolated processes retain actual dependencies and measure installed package boundaries."""
    dependencies = tmp_path / "actual-dependencies"
    dependencies.mkdir()
    for directory in site.getsitepackages():
        for dependency in Path(directory).iterdir():
            if dependency.name.startswith("fluctara_engine") or dependency.suffix == ".pth":
                continue
            destination = dependencies / dependency.name
            if not destination.exists():
                destination.symlink_to(dependency, target_is_directory=dependency.is_dir())
    if layout == "namespace":
        # A genuine importable namespace has no native artifact; it is not an absent engine.
        (dependencies / "fluctara_engine" / "fluctara_engine").mkdir(parents=True)
    elif layout == "missing-abi":
        binary = importlib.import_module("fluctara_engine.fluctara_engine")
        assert binary.__file__ is not None
        package = dependencies / "fluctara_engine"
        package.mkdir()
        header = "\n".join(Path(__file__).read_text().splitlines()[:7])
        # Actual compiled binary, with a package that omits its public Studio ABI exports.
        (package / "__init__.py").write_text(header + '\n"""Package export fault."""\n')
        (package / Path(binary.__file__).name).symlink_to(binary.__file__)
    source = Path(__file__).parents[2] / "src"
    program = """
import json,os
if os.environ.get('COVERAGE_PROCESS_CONFIG') or os.environ.get('COVERAGE_PROCESS_START'):
    import coverage
    coverage.process_startup()
from fluctara.studio.export_identity import studio_renderer_identity
try:
    identity=studio_renderer_identity()
except ImportError as error:
    print(json.dumps({'kind':type(error).__name__,'reason':str(error)}))
else:
    print(identity.model_dump_json())
"""
    result = subprocess.run(
        [sys.executable, "-B", "-S", "-c", program],
        env=dict(os.environ, PYTHONPATH=os.pathsep.join((str(dependencies), str(source)))),
        capture_output=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr.decode()
    observed = json.loads(result.stdout)
    if layout == "namespace":
        assert observed == {
            "kind": "ImportError",
            "reason": "Studio native renderer has no measurable artifact",
        }
    else:
        assert observed["toolchain"]["native"] == ("absent" if layout == "absent" else "legacy")
        assert observed["source_sha256"] == studio_renderer_identity().source_sha256
        assert len(observed["dependency_sha256"]) == 64


def test_renderer_identity_memoises_unchanged_artifacts_and_invalidates_on_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Repeated probes reuse verified digests/banners and invalidate when stat metadata changes."""
    fake_ffmpeg = tmp_path / "ffmpeg-shim"
    fake_ffmpeg.write_text("#!/bin/sh\necho 'ffmpeg version 6.1.1-test'\n", encoding="utf-8")
    fake_ffmpeg.chmod(0o755)
    fake_ffprobe = tmp_path / "ffprobe-shim"
    fake_ffprobe.write_text("#!/bin/sh\necho 'ffprobe version 6.1.1-test'\n", encoding="utf-8")
    fake_ffprobe.chmod(0o755)

    real_run = subprocess.run
    spawn_calls: list[list[str]] = []

    def counting_run(
        args: Sequence[str],
        *,
        stdin: int | None = None,
        capture_output: bool = False,
        check: bool = False,
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        spawn_calls.append([str(a) for a in args])
        return real_run(
            list(args),
            stdin=stdin,
            capture_output=capture_output,
            check=check,
            timeout=timeout,
        )

    monkeypatch.setattr(subprocess, "run", counting_run)
    with export_identity._CACHE_LOCK:
        export_identity._DIGEST_CACHE.clear()
        export_identity._PROBE_CACHE.clear()

    first = studio_renderer_identity(ffmpeg=str(fake_ffmpeg), ffprobe=str(fake_ffprobe))
    assert len(spawn_calls) == 2
    second = studio_renderer_identity(ffmpeg=str(fake_ffmpeg), ffprobe=str(fake_ffprobe))
    assert second == first
    assert len(spawn_calls) == 2

    # Mutating the executable changes its size/mtime, forcing an immediate re-probe and new digest.
    fake_ffmpeg.write_text("#!/bin/sh\necho 'ffmpeg version 6.1.2-updated'\n", encoding="utf-8")
    fake_ffmpeg.chmod(0o755)
    third = studio_renderer_identity(ffmpeg=str(fake_ffmpeg), ffprobe=str(fake_ffprobe))
    assert len(spawn_calls) == 3
    assert third.toolchain["ffmpeg"] == "ffmpeg version 6.1.2-updated"
    assert third.dependency_sha256 != first.dependency_sha256

    # An in-place overwrite of identical byte length that restores mtime still advances ctime_ns.
    prior_stat = fake_ffmpeg.stat()
    replacement_bytes = b"#!/bin/sh\necho 'ffmpeg version 6.1.2-patched'\n"
    assert len(replacement_bytes) == prior_stat.st_size
    time.sleep(0.02)
    with fake_ffmpeg.open("r+b") as handle:
        handle.seek(0)
        handle.write(replacement_bytes)
        handle.flush()
    os.utime(fake_ffmpeg, ns=(prior_stat.st_atime_ns, prior_stat.st_mtime_ns))
    post_stat = fake_ffmpeg.stat()
    assert post_stat.st_ino == prior_stat.st_ino
    assert post_stat.st_size == prior_stat.st_size
    assert post_stat.st_mtime_ns == prior_stat.st_mtime_ns
    assert post_stat.st_ctime_ns > prior_stat.st_ctime_ns
    fourth = studio_renderer_identity(ffmpeg=str(fake_ffmpeg), ffprobe=str(fake_ffprobe))
    assert len(spawn_calls) == 4
    assert fourth.toolchain["ffmpeg"] == "ffmpeg version 6.1.2-patched"
    assert fourth.dependency_sha256 != third.dependency_sha256

    # Bounded LRU eviction keeps both caches finite across arbitrary artifact churn.
    monkeypatch.setattr(export_identity, "_DIGEST_CACHE_LIMIT", 2)
    monkeypatch.setattr(export_identity, "_PROBE_CACHE_LIMIT", 1)
    for idx in range(4):
        sample = tmp_path / f"sample-{idx}.bin"
        sample.write_bytes(f"payload-{idx}".encode())
        expected = hashlib.sha256(sample.read_bytes()).hexdigest()
        assert export_identity._file_digest(sample) == expected
    assert len(export_identity._DIGEST_CACHE) <= 2

    alt_ffprobe = tmp_path / "ffprobe-alt"
    alt_ffprobe.write_text("#!/bin/sh\necho 'ffprobe version 6.1.3-alt'\n", encoding="utf-8")
    alt_ffprobe.chmod(0o755)
    studio_renderer_identity(ffmpeg=str(fake_ffmpeg), ffprobe=str(alt_ffprobe))
    assert len(export_identity._PROBE_CACHE) <= 1

    engine = importlib.import_module("fluctara_engine")
    binary = importlib.import_module("fluctara_engine.fluctara_engine")
    original_file = binary.__file__
    monkeypatch.setattr(binary, "__file__", None)
    with pytest.raises(ImportError, match="no measurable artifact"):
        studio_renderer_identity()
    monkeypatch.setattr(binary, "__file__", original_file)

    monkeypatch.setattr(engine, "RustStudioTonalStream", None)
    assert studio_renderer_identity().toolchain["native"] == "legacy"

    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    assert studio_renderer_identity().toolchain["native"] == "absent"
