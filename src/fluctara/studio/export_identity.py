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
from pathlib import Path

from fluctara.contracts.studio_export import ExportRendererIdentity


def _file_digest(path: Path) -> str:
    """Hash one actual installed source or native artifact in bounded chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(262144), b""):
            digest.update(block)
    return digest.hexdigest()


def studio_renderer_identity(*, ffmpeg: str | None = None) -> ExportRendererIdentity:
    """Measure current renderer sources, actual native binary and dependency versions.

    Parameters
    ----------
    ffmpeg : str or None
        Resolved encoder for compressed output; None for PCM-only execution.

    Returns
    -------
    ExportRendererIdentity
        Portable content hashes and actual runtime versions. Paths and account data
        are absent. A worker must compare this identity before dispatching its input.

    Raises
    ------
    OSError, ImportError, subprocess.SubprocessError
        A selected artifact cannot be measured or its executable is unavailable.

    Notes
    -----
    A genuinely absent optional native engine is recorded as absent. An installed
    engine that fails to import refuses rather than silently selecting another DSP.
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
    sources = {str(path.relative_to(package)): _file_digest(path) for path in paths}
    versions = {
        "python": platform.python_version(),
        "numpy": importlib.metadata.version("numpy"),
        "pydantic": importlib.metadata.version("pydantic"),
    }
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
    if ffmpeg is not None:
        result = subprocess.run(
            [ffmpeg, "-version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
            timeout=5,
        )
        versions["ffmpeg"] = result.stdout.decode("utf-8").splitlines()[0][:256]
        artifacts["ffmpeg"] = _file_digest(Path(ffmpeg))
    dependencies = {"versions": versions, "artifacts": artifacts}
    return ExportRendererIdentity(
        source_sha256=hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest(),
        dependency_sha256=hashlib.sha256(
            json.dumps(dependencies, sort_keys=True).encode()
        ).hexdigest(),
        toolchain=versions,
    )
