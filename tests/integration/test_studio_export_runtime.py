# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operator storage and codec runtime qualification
"""Exercise configured storage and installed executables before export admission."""

import json
import shutil
from pathlib import Path
from typing import TextIO

import pytest

from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.contracts.studio_project import StudioProjectContent, portable_studio_document
from fluctara.studio.export_runtime import StudioExportRuntime, StudioExportRuntimeUnavailable
from fluctara.studio.validation import normalize_studio_settings
from tests.integration.test_studio_export_render import manifest


def runtime(tmp_path: Path, **settings: object) -> StudioExportRuntime:
    """Validate finite operator settings on the test's private Samsung allocation."""
    return StudioExportRuntime.model_validate(
        {
            "billing_path": str(tmp_path / "billing.db"),
            "export_root": str(tmp_path / "exports"),
            **settings,
        }
    )


@pytest.mark.parametrize("field", ["billing_path", "export_root"])
@pytest.mark.parametrize("fault", ["relative", "system", "symlink", "proc", "ram", "sys"])
def test_unsafe_working_path_refuses_without_creating_storage(
    tmp_path: Path, field: str, fault: str
) -> None:
    """Neither store can acquire relative, system-backed or symlink-leaf custody."""
    target = tmp_path / "existing"
    target.write_bytes(b"original owner custody")
    link = tmp_path / "link"
    link.symlink_to(target)
    value = {
        "relative": "relative",
        "system": "/usr/bin/exports",
        "symlink": str(link),
        "proc": "/proc/exports",
        "ram": "/dev/shm/exports",
        "sys": "/sys/exports",
    }[fault]
    with pytest.raises(ValueError, match="storage|filesystem"):
        runtime(tmp_path, **{field: value})
    assert target.read_bytes() == b"original owner custody"
    assert not (tmp_path / "exports").exists()


@pytest.mark.parametrize("field", ["DURATION_SECONDS", "MASTER_BYTES", "JOB_SECONDS"])
def test_malformed_environment_bound_refuses_before_storage_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    """Invalid integer operator configuration never acquires an output directory."""
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_" + field, "invalid")
    with pytest.raises(ValueError):
        StudioExportRuntime.from_environment(str(tmp_path / "billing.db"))
    assert not (tmp_path / "exports").exists()


@pytest.mark.parametrize("enabled", ["true", "false", "invalid"])
def test_environment_requires_explicit_admission_vocabulary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enabled: str
) -> None:
    """Only the two documented admission values produce immutable operator settings."""
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORTS_ENABLED", enabled)
    if enabled == "invalid":
        with pytest.raises(ValueError, match="true or false"):
            StudioExportRuntime.from_environment(str(tmp_path / "billing.db"))
    else:
        selected = StudioExportRuntime.from_environment(str(tmp_path / "billing.db"))
        assert selected.admission_enabled is (enabled == "true")
        assert selected.export_root == str(tmp_path / "exports")
    assert not (tmp_path / "exports").exists()


def test_existing_public_directory_is_not_reclassified_as_private(tmp_path: Path) -> None:
    """Explicit unsafe permissions refuse while the owner's previous file survives."""
    selected = runtime(tmp_path)
    directory = Path(selected.export_root)
    directory.mkdir(mode=0o700)
    previous = directory / "previous"
    previous.write_bytes(b"original owner file")
    directory.chmod(0o755)
    with pytest.raises(OSError, match="private directory"):
        selected.prepare_storage()
    assert previous.read_bytes() == b"original owner file"
    assert directory.stat().st_mode & 0o777 == 0o755


def test_oversized_mount_metadata_refuses_before_creating_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bound kernel-metadata reads; an oversized negative fixture cannot bless storage."""
    kernel = Path("/proc/self/mountinfo")
    actual = kernel.read_text()
    oversized = tmp_path / "oversized-mountinfo"
    oversized.write_text(actual * (262144 // len(actual) + 1))
    original_open = Path.open

    def open_mount_table(path: Path, *, encoding: str) -> TextIO:
        """Redirect only the real kernel-table read to retained oversized metadata."""
        assert path == kernel
        return original_open(oversized, encoding=encoding)

    monkeypatch.setattr(Path, "open", open_mount_table)
    with pytest.raises(OSError, match="verification bound"):
        runtime(tmp_path)
    assert not (tmp_path / "exports").exists()


@pytest.mark.parametrize("bound", [{"max_duration_s": 1}, {"max_master_bytes": 44}])
def test_frozen_input_exceeding_operator_bounds_refuses_before_storage(
    tmp_path: Path, bound: dict[str, int]
) -> None:
    """A validated input cannot bypass tighter duration or capacity selected by its host."""
    original = manifest()
    content = StudioProjectContent.model_validate(
        {
            "title": "Actual duration refusal",
            "settings": {"generator": "binaural", "parameters": {"duration_s": 2.0}},
        }
    )
    content = content.model_copy(update={"settings": normalize_studio_settings(content.settings)})
    frozen = StudioExportManifest.model_validate(
        {
            **original.model_dump(),
            "portable": portable_studio_document(content),
            "frame_count": 2 * original.sample_rate_hz,
        }
    )
    with pytest.raises(ValueError, match="execution bound"):
        runtime(tmp_path, **bound).check_input(frozen)
    assert not (tmp_path / "exports").exists()


def test_real_storage_check_preserves_files_and_refuses_reported_capacity_loss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check genuine free space, then inject a capacity refusal into the public check."""
    selected = runtime(tmp_path)
    frozen = manifest()
    selected.check_input(frozen)
    partial = Path(selected.export_root) / "previous-partial"
    partial.write_bytes(b"retained original partial")
    observed = shutil.disk_usage(selected.export_root)
    assert observed.free > 44 + frozen.frame_count * 6
    monkeypatch.setattr(shutil, "disk_usage", lambda path: observed._replace(free=0))
    with pytest.raises(OSError, match="insufficient space"):
        selected.check_input(frozen)
    assert partial.read_bytes() == b"retained original partial"


@pytest.mark.parametrize("format_name", ["flac", "mp3", "audiovisual"])
def test_actual_ffmpeg_catalogue_proves_selected_codec_capability(
    tmp_path: Path, format_name: str
) -> None:
    """Admission requires installed encoders and the actual deadline executable."""
    encoder, deadline = runtime(tmp_path).codec_paths(format_name)
    assert Path(encoder).is_file() and Path(deadline).is_file()
    assert not (tmp_path / "exports").exists()


@pytest.mark.parametrize(
    "fault", ["encoder", "deadline", "limiter", "catalogue", "exec", "timeout"]
)
def test_unavailable_or_unverifiable_codec_refuses_with_no_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Real lookup, exit, executable format and deadline failures prohibit admission."""
    settings: dict[str, object] = {}
    if fault == "encoder":
        settings["ffmpeg"] = str(tmp_path / "missing")
    elif fault == "deadline":
        settings["timeout_command"] = str(tmp_path / "missing")
    elif fault == "limiter":
        directory = tmp_path / "executables"
        directory.mkdir(mode=0o700)
        for name in ("ffmpeg", "timeout"):
            installed = shutil.which(name)
            assert installed is not None
            (directory / name).symlink_to(installed)
        monkeypatch.setenv("PATH", str(directory))
    elif fault == "catalogue":
        settings["ffmpeg"] = "/usr/bin/true"
    else:
        executable = tmp_path / "refused-encoder"
        executable.write_text(
            "invalid executable" if fault == "exec" else "#!/bin/sh\nexec /usr/bin/sleep 6\n"
        )
        executable.chmod(0o700)
        settings["ffmpeg"] = str(executable)
    with pytest.raises(StudioExportRuntimeUnavailable, match="unavailable|verified|installed"):
        runtime(tmp_path, **settings).codec_paths("flac")
    assert not (tmp_path / "exports").exists()


def test_pcm_is_independent_of_codecs_and_unknown_format_cannot_probe(tmp_path: Path) -> None:
    """WAV needs no encoder; unsupported formats refuse before starting a process."""
    selected = runtime(tmp_path, ffmpeg="missing", timeout_command="missing")
    assert selected.codec_paths("wav") == ("missing", "missing")
    with pytest.raises(ValueError, match="Unsupported"):
        selected.codec_paths("ogg")
    assert not (tmp_path / "exports").exists()


@pytest.mark.parametrize(
    "name,value",
    [
        ("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "invalid"),
        ("FLUCTARA_STUDIO_AUDIOVISUAL_PACKAGE_BYTES", "invalid"),
        ("FLUCTARA_STUDIO_AUDIOVISUAL_PACKAGE_BYTES", "1048575"),
        ("FLUCTARA_STUDIO_AUDIOVISUAL_PACKAGE_BYTES", "268435457"),
    ],
)
def test_audiovisual_operator_bounds_refuse_without_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """Malformed AV admission or a package bound outside 1–256 MiB cannot acquire custody."""
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        StudioExportRuntime.from_environment(str(tmp_path / "billing.db"))
    assert not (tmp_path / "exports").exists()


def test_missing_audiovisual_probe_refuses_before_storage(tmp_path: Path) -> None:
    """An installed encoder alone cannot authorise an unverifiable audiovisual output."""
    selected = runtime(tmp_path, ffprobe=str(tmp_path / "missing-probe"))
    with pytest.raises(StudioExportRuntimeUnavailable, match="inspection is unavailable"):
        selected.codec_paths("audiovisual")
    assert not (tmp_path / "exports").exists()


def test_audiovisual_storage_reserves_bounded_partials_and_encrypted_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A complete media/copy capacity shortfall refuses while original partials survive."""
    value: object = json.loads(
        (Path(__file__).parents[1] / "fixtures/studio-audiovisual-vectors.json").read_text()
    )
    assert isinstance(value, dict)
    frozen = StudioExportManifest.model_validate(value["manifest"])
    selected = runtime(tmp_path, max_audiovisual_bytes=2**20)
    selected.check_input(frozen)
    previous = Path(selected.export_root) / "retained-partial"
    previous.write_bytes(b"original operation custody")
    master_bytes = 44 + frozen.frame_count * 2 * (frozen.settings.bit_depth // 8)
    required = master_bytes + 4 * selected.max_audiovisual_bytes + 2 * 2**20
    actual = shutil.disk_usage(selected.export_root)
    assert actual.free >= required
    monkeypatch.setattr(shutil, "disk_usage", lambda path: actual._replace(free=required - 1))
    with pytest.raises(OSError, match="insufficient space"):
        selected.check_input(frozen)
    assert previous.read_bytes() == b"original operation custody"
