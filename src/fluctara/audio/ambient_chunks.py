# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native ambient packet rendering
"""Serialize bounded source PCM, not a multi-codec export or regenerated carrier."""

from __future__ import annotations

import hashlib
import struct

from fluctara.audio.ambient_headroom import admit_bed
from fluctara.audio.soundscape_library import get_soundscape_source
from fluctara.audio.synthesizer import AudioSynthesizer, ProceduralSoundscapeAssetParams
from fluctara.contracts.ambient_playback import (
    MAX_HEADER_BYTES,
    AmbientChunkHeader,
    AmbientChunkHeaderV2,
    AmbientChunkRequest,
    AmbientChunkRequestV2,
)


class AmbientChunkError(Exception):
    """Stable public failure with no native traceback or data in its message."""

    def __init__(self, status: int, code: str) -> None:
        """Expose the HTTP status and stable error code to the caller."""
        super().__init__(code)
        self.status = status
        self.code = code


def render_ambient_chunk(request: AmbientChunkRequest | AmbientChunkRequestV2) -> bytes:
    """Return uint32-le header length, UTF-8 JSON header, then mono f32le PCM.

    Native source identity, interval and PCM validity are checked before packet
    publication. The raw PCM digest is distinct from native canonical digests.

    A v2 request also declares the carrier the bed will play under and the level
    it asks for. That level is decided here, from the declaration, and returned in
    the header: a request whose carrier leaves no room is refused before any audio
    is rendered, and one asking for more than it may have is served the level it
    may have. A v1 request declares no carrier, so there is nothing to enforce a
    level against and none is issued.
    """
    try:
        source = get_soundscape_source(request.source_id, request.source_version)
    except KeyError:
        raise AmbientChunkError(404, "ambient_source_unknown") from None
    if source["lifecycle"] != "active":
        raise AmbientChunkError(410, "ambient_source_inactive")
    if request.start_frame + request.frame_count > (
        source["approved_use_window_seconds"] * request.sample_rate_hz
    ):
        raise AmbientChunkError(422, "ambient_source_window_exceeded")
    admitted_bed_gain_db: float | None = None
    if isinstance(request, AmbientChunkRequestV2):
        # Before synthesis, not after: a bed that cannot be admitted should cost
        # neither the render nor the bytes on the wire.
        admission = admit_bed(request.carrier, request.bed_gain_db)
        if admission.gain_db is None:
            raise AmbientChunkError(422, admission.reason_code)
        admitted_bed_gain_db = admission.gain_db
    try:
        pcm, manifest = AudioSynthesizer(request.sample_rate_hz).procedural_soundscape_asset(
            ProceduralSoundscapeAssetParams(
                source_id=request.source_id,
                source_version=request.source_version,
                start_frame=request.start_frame,
                frame_count=request.frame_count,
            )
        )
    except ImportError, RuntimeError, ValueError:
        raise AmbientChunkError(503, "ambient_renderer_unavailable") from None
    expected = {
        "sample_rate_hz": request.sample_rate_hz,
        "start_frame": request.start_frame,
        "frame_count": request.frame_count,
        "channel_count": 1,
        "passed": True,
    }
    native_source = manifest.get("source")
    if not isinstance(native_source, dict) or any(
        manifest.get(key) != value for key, value in expected.items()
    ):
        raise AmbientChunkError(503, "ambient_renderer_invalid")
    for key in (
        "source_id",
        "version",
        "kind",
        "seed",
        "generator_algorithm",
        "approved_use_window_seconds",
    ):
        if native_source.get(key) != source[key]:
            raise AmbientChunkError(503, "ambient_renderer_invalid")
    payload = pcm.astype("<f4").tobytes()
    interval = request.model_dump(exclude={"schema_version", "carrier", "bed_gain_db"})
    model: type[AmbientChunkHeader] | type[AmbientChunkHeaderV2] = (
        AmbientChunkHeader if admitted_bed_gain_db is None else AmbientChunkHeaderV2
    )
    versioned: dict[str, object] = (
        {"schema_version": "fluctara.ambient-chunk.v1"}
        if admitted_bed_gain_db is None
        else {
            "schema_version": "fluctara.ambient-chunk.v2",
            "admitted_bed_gain_db": admitted_bed_gain_db,
        }
    )
    try:
        header = (
            model.model_validate(
                {
                    **interval,
                    **versioned,
                    "kind": source["kind"],
                    "seed": str(source["seed"]),
                    "generator_version": source["generator_algorithm"],
                    "approved_use_window_seconds": source["approved_use_window_seconds"],
                    "channels": 1,
                    "encoding": "f32le",
                    "pcm_sha256": hashlib.sha256(payload).hexdigest(),
                    "source_manifest_sha256": native_source.get("source_record_sha256"),
                }
            )
            .model_dump_json()
            .encode("utf-8")
        )
    except ValueError:
        raise AmbientChunkError(503, "ambient_renderer_invalid") from None
    if len(header) > MAX_HEADER_BYTES:
        raise AmbientChunkError(503, "ambient_header_too_large")
    return struct.pack("<I", len(header)) + header + payload
