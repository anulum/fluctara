# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Explicit local export execution bounds
"""Validate operator-selected durable storage without assuming a hosted deployment."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Set
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings
from fluctara.contracts.studio_export import StudioExportManifest

#: Filesystems that keep files across restarts on local storage. RAM and kernel
#: pseudo filesystems are absent, so storage on them refuses.
DURABLE_FILESYSTEMS: Final = frozenset({"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs"})

#: Characters of ``/proc/self/mountinfo`` read at most; a longer table refuses
#: instead of being judged from a truncated read.
MOUNTINFO_LIMIT: Final = 262144

#: Upper bound on parallel Studio export worker slots per host.
MAX_CONCURRENT_EXPORTS: Final = 8

#: Lower and upper bounds on optional per-job virtual memory limits (``RLIMIT_AS``).
MIN_MEMORY_BYTES: Final = 32 * 2**20
MAX_MEMORY_BYTES: Final = 64 * 2**30

#: Upper bound on automatic crash re-leases per Studio export job.
MAX_CRASH_RE_LEASES: Final = 3


def read_mountinfo() -> str:
    """Read the mount table up to one character past :data:`MOUNTINFO_LIMIT`.

    Returns
    -------
    str
        Contents of ``/proc/self/mountinfo``; an oversized table stays detectable by
        :func:`durable_device_ids`.
    """
    with Path("/proc/self/mountinfo").open(encoding="utf-8") as mounts:
        return mounts.read(MOUNTINFO_LIMIT + 1)


def durable_device_ids(mountinfo: str) -> frozenset[str]:
    """Return the ``major:minor`` devices mounted with a durable filesystem.

    Parameters
    ----------
    mountinfo : str
        Contents of ``/proc/self/mountinfo``.

    Returns
    -------
    frozenset[str]
        Device identifiers of the mounts whose type is in :data:`DURABLE_FILESYSTEMS`.
        A line too short to name a type contributes nothing.

    Raises
    ------
    OSError
        If ``mountinfo`` exceeds :data:`MOUNTINFO_LIMIT`.
    """
    if len(mountinfo) > MOUNTINFO_LIMIT:
        raise OSError("Studio export storage mount information exceeds its verification bound")
    return frozenset(
        fields[2]
        for line in mountinfo.splitlines()
        if len(fields := line.split()) >= 4 and fields[-3] in DURABLE_FILESYSTEMS
    )


def on_durable_storage(
    path: Path,
    durable_devices: Set[str],
    root_device: int,
    *,
    stat: Callable[[Path], os.stat_result] = Path.stat,
    exists: Callable[[Path], bool] = Path.exists,
) -> bool:
    """Return whether ``path`` would live on a durable filesystem other than the root one.

    The device is that of the nearest existing ancestor, so a directory that does not
    exist yet is judged by where it would be created.

    Parameters
    ----------
    path : Path
        Absolute candidate path; it need not exist.
    durable_devices : Set[str]
        ``major:minor`` identifiers from :func:`durable_device_ids`.
    root_device : int
        ``st_dev`` of the system root filesystem, which never counts as durable custody.
    stat : Callable[[Path], os.stat_result]
        Filesystem lookups, replaceable so the rule can be proven on recorded mount tables.
    exists : Callable[[Path], bool]
        Filesystem lookups, replaceable so the rule can be proven on recorded mount tables.

    Returns
    -------
    bool
        True when the backing device is durable and is not the root device.
    """
    existing = path
    while not exists(existing) and existing.parent != existing:
        existing = existing.parent
    device = stat(existing).st_dev
    return device != root_device and f"{os.major(device)}:{os.minor(device)}" in durable_devices


def _optional_int_env(name: str) -> int | None:
    """Parse an optional integer environment variable, returning ``None`` when unset or empty."""
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return None
    return int(raw)


class StudioExportRuntimeUnavailable(RuntimeError):
    """The selected maintained renderer or codec cannot execute on this host."""


class StudioExportRuntime(BaseModel):
    """Immutable process configuration; admission can stop while retained reads remain.

    Paths must be absolute and reside on ext2/3/4, XFS, Btrfs, F2FS or ZFS,
    outside the system root filesystem. RAM and kernel pseudo filesystems refuse.
    The billing database retains encrypted assets; the export root retains named
    working files, including failed partials. Neither location is guessed or cleaned.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    billing_path: str = Field(min_length=1, max_length=4096)
    export_root: str = Field(min_length=1, max_length=4096)
    admission_enabled: bool = False
    audiovisual_enabled: bool = False
    max_duration_s: int = Field(default=300, ge=1, le=21600)
    max_master_bytes: int = Field(default=128 * 2**20, ge=44, le=2**32 - 1)
    max_audiovisual_bytes: int = Field(default=256 * 2**20, ge=2**20, le=256 * 2**20)
    job_seconds: int = Field(default=120, ge=1, le=21600)
    max_concurrent_exports: int = Field(default=1, ge=1, le=MAX_CONCURRENT_EXPORTS)
    max_cpu_seconds: int | None = Field(default=None, ge=1, le=21600)
    max_memory_bytes: int | None = Field(default=None, ge=MIN_MEMORY_BYTES, le=MAX_MEMORY_BYTES)
    max_crash_re_leases: int = Field(default=1, ge=0, le=MAX_CRASH_RE_LEASES)
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    timeout_command: str = "timeout"

    @model_validator(mode="after")
    def durable_paths(self) -> Self:
        """Refuse volatile, relative, symlink-leaf or system-root working custody."""
        durable_devices = durable_device_ids(read_mountinfo())
        root_device = Path("/").stat().st_dev
        for value in (self.billing_path, self.export_root):
            path = Path(value)
            if not path.is_absolute() or path.is_symlink():
                raise ValueError("Studio exports require absolute private storage paths")
            if not on_durable_storage(path, durable_devices, root_device):
                raise ValueError(
                    "Studio export storage requires a persistent non-system filesystem"
                )
        return self

    @classmethod
    def from_environment(cls, billing_path: str) -> StudioExportRuntime:
        """Read explicit operator storage and finite bounds, refusing malformed settings.

        Missing export storage refuses even when admission is disabled. Callers that
        only enumerate retained jobs need no runtime or export-root initialization.
        """
        enabled = os.environ.get("FLUCTARA_STUDIO_EXPORTS_ENABLED", "false")
        if enabled not in {"true", "false"}:
            raise ValueError("Studio export admission must be true or false")
        audiovisual = os.environ.get("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "false")
        if audiovisual not in {"true", "false"}:
            raise ValueError("Audiovisual export admission must be true or false")
        return cls(
            billing_path=billing_path,
            export_root=os.environ.get("FLUCTARA_STUDIO_EXPORT_ROOT", ""),
            admission_enabled=enabled == "true",
            audiovisual_enabled=audiovisual == "true",
            max_duration_s=int(os.environ.get("FLUCTARA_STUDIO_EXPORT_DURATION_SECONDS", "300")),
            max_master_bytes=int(
                os.environ.get("FLUCTARA_STUDIO_EXPORT_MASTER_BYTES", str(128 * 2**20))
            ),
            max_audiovisual_bytes=int(
                os.environ.get("FLUCTARA_STUDIO_AUDIOVISUAL_PACKAGE_BYTES", str(256 * 2**20))
            ),
            job_seconds=int(os.environ.get("FLUCTARA_STUDIO_EXPORT_JOB_SECONDS", "120")),
            max_concurrent_exports=int(os.environ.get("FLUCTARA_STUDIO_EXPORT_WORKERS", "1")),
            max_cpu_seconds=_optional_int_env("FLUCTARA_STUDIO_EXPORT_CPU_SECONDS"),
            max_memory_bytes=_optional_int_env("FLUCTARA_STUDIO_EXPORT_MEMORY_BYTES"),
            max_crash_re_leases=int(os.environ.get("FLUCTARA_STUDIO_EXPORT_MAX_RELEASES", "1")),
            ffmpeg=os.environ.get("FLUCTARA_STUDIO_EXPORT_FFMPEG", "ffmpeg"),
            ffprobe=os.environ.get("FLUCTARA_STUDIO_EXPORT_FFPROBE", "ffprobe"),
            timeout_command=os.environ.get("FLUCTARA_STUDIO_EXPORT_TIMEOUT", "timeout"),
        )

    def prepare_storage(self) -> None:
        """Create only configured private roots; existing files and partials survive."""
        root = Path(self.export_root)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not root.is_dir() or root.stat().st_mode & 0o077:
            raise OSError("Studio export working storage must be a private directory")

    def check_input(self, manifest: StudioExportManifest) -> None:
        """Check frozen bounds and actual filesystem space before admission or rendering.

        Space checks are advisory; actual filesystem and ciphertext-budget failures
        still refuse publication without overwriting prior assets. Compressed output
        retains its PCM master and needs a second bounded file. Encrypted publication
        uses a spool beside the billing database, so both filesystems are checked.
        """
        size = 44 + manifest.frame_count * 2 * (manifest.settings.bit_depth // 8)
        if (
            manifest.frame_count > manifest.sample_rate_hz * self.max_duration_s
            or size > self.max_master_bytes
        ):
            raise ValueError("Frozen Studio export exceeds the configured execution bound")
        self.prepare_storage()
        required = (
            size + 4 * self.max_audiovisual_bytes + 2 * 2**20
            if isinstance(manifest.settings, StudioAudiovisualSettings)
            else size * 3 + 2**20
        )
        for location in (Path(self.export_root), Path(self.billing_path).parent):
            if shutil.disk_usage(location).free < required:
                raise OSError("Studio export working storage has insufficient space")

    def codec_paths(self, format_name: str) -> tuple[str, str]:
        """Require actual encoder capability before reserving compressed export work.

        Resolve both executables and inspect FFmpeg's installed encoder catalogue
        with a finite deadline. A missing binary, unavailable codec or failed
        capability probe is an execution refusal, rather than invalid user input.
        PCM output does not depend on either executable.
        """
        if format_name == "wav":
            return self.ffmpeg, self.timeout_command
        if format_name not in {"flac", "mp3", "audiovisual"}:
            raise ValueError("Unsupported Studio export format")
        encoder = shutil.which(self.ffmpeg)
        deadline = shutil.which(self.timeout_command)
        if encoder is None or deadline is None or shutil.which("prlimit") is None:
            raise StudioExportRuntimeUnavailable("Studio export codec execution is unavailable")
        if format_name == "audiovisual":
            self.audiovisual_probe_path()
        try:
            catalogue = subprocess.run(
                [encoder, "-hide_banner", "-encoders"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
                timeout=5,
            )
        except OSError, subprocess.SubprocessError:
            raise StudioExportRuntimeUnavailable(
                "Studio export codec capability could not be verified"
            ) from None
        required = (
            {"ffv1", "libx264", "aac", "png", "pcm_s16le", "pcm_s24le", "pcm_f32le"}
            if format_name == "audiovisual"
            else {"flac" if format_name == "flac" else "libmp3lame"}
        )
        available = {
            fields[1]
            for line in catalogue.stdout.decode("utf-8", errors="replace").splitlines()
            if len(fields := line.split()) >= 2 and fields[0].startswith(("A", "V"))
        }
        if not required <= available:
            raise StudioExportRuntimeUnavailable("Studio export codec is not installed")
        return encoder, deadline

    def audiovisual_probe_path(self) -> str:
        """Resolve the actual audiovisual probe without creating storage or starting a worker.

        Returns
        -------
        str
            Absolute local ffprobe executable for frozen audiovisual identity.

        Raises
        ------
        StudioExportRuntimeUnavailable
            The configured probe executable is unavailable.
        """
        probe = shutil.which(self.ffprobe)
        if probe is None:
            raise StudioExportRuntimeUnavailable("Audiovisual media inspection is unavailable")
        return probe
