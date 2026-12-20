# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measured Studio renderer provenance
"""Bind frozen export input to actual maintained code and loaded runtime artifacts."""

import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import platform
import subprocess
import threading
from collections import OrderedDict
from pathlib import Path

from fluctara.contracts.studio_export import ExportRendererIdentity

_StatKey = tuple[str, int, int, int, int, int]
_ProbeKey = tuple[str, str, int, int, int, int, int]

_DIGEST_CACHE_LIMIT = 256
_PROBE_CACHE_LIMIT = 32
_CACHE_LOCK = threading.Lock()
_DIGEST_CACHE: OrderedDict[_StatKey, str] = OrderedDict()
_PROBE_CACHE: OrderedDict[_ProbeKey, tuple[str, str]] = OrderedDict()


def _stat_key(path: Path) -> _StatKey:
    """Return a cache key bound to the target file's device, inode, mtime, ctime, and size."""
    stat_result = path.stat()
    return (
        str(path),
        stat_result.st_dev,
        stat_result.st_ino,
        stat_result.st_mtime_ns,
        stat_result.st_ctime_ns,
        stat_result.st_size,
    )


def _file_digest(path: Path) -> str:
    """Hash one installed source or native artifact in bounded chunks with stat memoisation."""
    key = _stat_key(path)
    with _CACHE_LOCK:
        cached = _DIGEST_CACHE.get(key)
        if cached is not None:
            _DIGEST_CACHE.move_to_end(key)
            return cached
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(262144), b""):
            digest.update(block)
    computed = digest.hexdigest()
    with _CACHE_LOCK:
        _DIGEST_CACHE[key] = computed
        _DIGEST_CACHE.move_to_end(key)
        while len(_DIGEST_CACHE) > _DIGEST_CACHE_LIMIT:
            _DIGEST_CACHE.popitem(last=False)
    return computed


def _probe_media_executable(name: str, executable: str) -> tuple[str, str]:
    """Verify a media executable's version banner and SHA-256 digest with stat memoisation."""
    exec_path = Path(executable)
    key: _ProbeKey = (name, *_stat_key(exec_path))
    with _CACHE_LOCK:
        cached = _PROBE_CACHE.get(key)
        if cached is not None:
            _PROBE_CACHE.move_to_end(key)
            return cached
    result = subprocess.run(
        [executable, "-version"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=5,
    )
    lines = result.stdout.decode("utf-8").splitlines()
    if not lines or not lines[0].startswith(name + " version "):
        raise OSError("Studio media executable version could not be verified")
    version_line = lines[0][:256]
    artifact_digest = _file_digest(exec_path)
    pair = (version_line, artifact_digest)
    with _CACHE_LOCK:
        _PROBE_CACHE[key] = pair
        _PROBE_CACHE.move_to_end(key)
        while len(_PROBE_CACHE) > _PROBE_CACHE_LIMIT:
            _PROBE_CACHE.popitem(last=False)
    return pair


def studio_renderer_identity(
    *, ffmpeg: str | None = None, ffprobe: str | None = None
) -> ExportRendererIdentity:
    """Measure current renderer sources, actual native binary and dependency versions.

    Parameters
    ----------
    ffmpeg : str | None
        Resolved encoder for compressed output; None for PCM-only execution.
    ffprobe : str | None
        Resolved audiovisual probe. Its presence includes the existing field,
        palette, screening and SciPy dependencies in the audiovisual identity.

    Returns
    -------
    ExportRendererIdentity
        Portable content hashes and actual runtime versions. Paths and account data
        are absent. A worker must compare this identity before dispatching its input.

    Raises
    ------
    ImportError
        The native renderer has no measurable implementation.
    ValueError
        The audiovisual tool identities are incomplete.

    Notes
    -----
    A genuinely absent optional native engine is recorded as absent. An installed
    engine that fails to import refuses rather than silently selecting another DSP.

    ``OSError, ImportError, subprocess.SubprocessError`` — A selected artifact
    cannot be measured or its executable is unavailable.
    """
    package = Path(__file__).resolve().parents[1]
    paths = sorted(
        set(package.glob("audio/**/*.py"))
        | set(package.glob("studio/export*.py"))
        | set(package.glob("contracts/studio*.py"))
        | {
            package / "studio/validation.py",
            package / "api/v1/audio.py",
            package / "api/v1/audio_catalogue.py",
        }
    )
    if ffprobe is not None:
        if ffmpeg is None:
            raise ValueError("Audiovisual identity requires both encoder and probe")
        paths = sorted(
            set(paths)
            | {
                package / "audiovisual/programme_video_visuals.py",
                package / "audiovisual/film_media.py",
                package / "audiovisual/film_manifest.py",
                package / "cymatics/fields.py",
                package / "visualization/vocabulary.py",
            }
        )
    sources = {str(path.relative_to(package)): _file_digest(path) for path in paths}
    versions = {
        "python": platform.python_version(),
        "numpy": importlib.metadata.version("numpy"),
        "pydantic": importlib.metadata.version("pydantic"),
    }
    if ffprobe is not None:
        versions["scipy"] = importlib.metadata.version("scipy")
    artifacts: dict[str, str] = {}
    if importlib.util.find_spec("fluctara_engine") is None:
        versions["native"] = "absent"
    else:
        engine = importlib.import_module("fluctara_engine")
        binary = importlib.import_module("fluctara_engine.fluctara_engine")
        if binary.__file__ is None:
            raise ImportError("Studio native renderer has no measurable artifact")
        artifacts["native"] = _file_digest(Path(binary.__file__))
        versions["native"] = (
            "studio-streams.v1"
            if all(
                callable(getattr(engine, name, None))
                for name in ("RustStudioTonalStream", "RustStudioNoiseStream")
            )
            else "legacy"
        )
    for name, executable in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)):
        if executable is None:
            continue
        version_line, artifact_digest = _probe_media_executable(name, executable)
        versions[name] = version_line
        artifacts[name] = artifact_digest
    dependencies = {"versions": versions, "artifacts": artifacts}
    return ExportRendererIdentity(
        renderer=(
            "fluctara.studio-audiovisual-renderer.v1"
            if ffprobe is not None
            else "fluctara.studio-audio-renderer.v1"
        ),
        source_sha256=hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest(),
        dependency_sha256=hashlib.sha256(
            json.dumps(dependencies, sort_keys=True).encode()
        ).hexdigest(),
        toolchain=versions,
    )
