# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frame-domain Studio composition contracts
"""Validate independent carrier compositions without granting ambient admission.

Scene order defines contiguous frame intervals. Volume automation multiplies
the existing player envelope; it never changes oscillator frequency or phase.
The interpolation on a point describes the interval leading INTO that point.
Muted scenes retain their clock and oscillator phase, as do non-solo scenes
when any scene is soloed. No ambient or visual source can enter this format.
"""

import hashlib
import json
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.ambient_scene import SceneBody, SolfeggioBody, TransitionCurve

Frame = Annotated[int, Field(strict=True, ge=0, le=48_000 * 6 * 3600)]
Gain = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Identifier = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


def visible_text(value: str) -> str:
    """Return trimmed, UTF-8 visible text.

    Parameters
    ----------
    value : str
        Submitted timeline title or label.

    Returns
    -------
    str
        Nonempty text with surrounding whitespace removed.

    Raises
    ------
    ValueError
        Text contains a control character or has no visible content.

    Notes
    -----
    ``UnicodeEncodeError`` — Text contains a surrogate that cannot be represented as
    UTF-8.
    """
    if any(ord(character) < 32 for character in value):
        raise ValueError("timeline text must contain visible characters")
    value = value.strip()
    if not value:
        raise ValueError("timeline text must contain visible characters")
    value.encode("utf-8")
    return value


class VolumePoint(BaseModel):
    """One scene-relative gain knot.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    frame : Frame
        Nonnegative sample frame relative to the scene start.
    value : Gain
        Finite attenuation multiplier between zero and one.
    rule : Literal['step', 'linear']
        Interpolation arriving from the preceding knot.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    frame: Frame
    value: Gain
    rule: Literal["step", "linear"]


class TimelineScene(BaseModel):
    """An oscillator scene retained even when muted.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    id : Identifier
        Stable scene identity within the composition.
    label : str
        Visible scene title.
    duration_frames : Frame
        Positive scene length at the composition's authored sample rate.
    transition_frames : Frame
        Entry envelope length within the scene duration.
    transition_curve : TransitionCurve
        Supported boundary interpolation curve.
    body : SceneBody
        Existing validated carrier or noise parameters.
    muted : bool
        Audibility controls that preserve duration and oscillator phase.
    solo : bool
        Audibility controls that preserve duration and oscillator phase.
    volume : list[VolumePoint]
        Ordered, scene-relative gain knots beginning at frame zero.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    id: Identifier
    label: str = Field(min_length=1, max_length=160)
    duration_frames: Frame = Field(ge=1)
    transition_frames: Frame
    transition_curve: TransitionCurve
    body: SceneBody
    muted: bool
    solo: bool
    volume: list[VolumePoint] = Field(min_length=1, max_length=128)

    _label = field_validator("label")(visible_text)

    @model_validator(mode="after")
    def ordered_volume(self) -> Self:
        """Validate scene-local automation and the existing carrier bound.

        Returns
        -------
        Self
            Scene with ordered, zero-anchored gain points inside its interval.

        Raises
        ------
        ValueError
            Automation, transition duration or solfeggio frequency is unsupported.
        """
        frames = [point.frame for point in self.volume]
        if frames[0] != 0 or any(b <= a for a, b in zip(frames, frames[1:], strict=False)):
            raise ValueError("volume points must start at zero and strictly increase")
        if frames[-1] > self.duration_frames or self.transition_frames > self.duration_frames:
            raise ValueError("scene automation or transition exceeds duration")
        if isinstance(self.body, SolfeggioBody) and self.body.frequency_hz > 2000:
            raise ValueError(
                "timeline solfeggio frequency exceeds the existing player's 2000 Hz bound"
            )
        return self


class TimelineMarker(BaseModel):
    """A global annotation, including the terminal boundary.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    id : Identifier
        Stable identity distinct from all other scene and marker identities.
    frame : Frame
        Exact sample frame relative to the composition start.
    label : str
        Visible annotation text.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    id: Identifier
    frame: Frame
    label: str = Field(min_length=1, max_length=160)

    _label = field_validator("label")(visible_text)


class StudioTimelineContent(BaseModel):
    """Version-two composition; version-one generator projects remain a separate type.

    Only stereo identity is admitted, without implicit carrier attenuation.
    Frame bounds are authored at 44100 or 48000 Hz. The existing player's minimum
    20 ms boundary ramp is explicit in the saved contract rather than silently
    extending a short scene or transition during playback.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    schema_version : Literal['fluctara.studio-project.v2']
        Supported timeline content identifier, fluctara.studio-project.v2.
    title : str
        Visible composition title.
    sample_rate_hz : Literal[44100, 48000]
        Rate defining every authored frame interval.
    master_volume : Gain
        Finite attenuation multiplier between zero and one.
    loop : bool
        Whether playback repeats the complete composition.
    scenes : list[TimelineScene]
        Contiguous carrier lane in authored order, bounded to 64 scenes.
    markers : list[TimelineMarker]
        Global frame annotations, bounded to 128 entries.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    schema_version: Literal["fluctara.studio-project.v2"] = "fluctara.studio-project.v2"
    title: str = Field(min_length=1, max_length=160)
    sample_rate_hz: Literal[44_100, 48_000]
    master_volume: Gain
    loop: bool
    scenes: list[TimelineScene] = Field(min_length=1, max_length=64)
    markers: list[TimelineMarker] = Field(max_length=128)

    _title = field_validator("title")(visible_text)

    @model_validator(mode="after")
    def bounded_schedule(self) -> Self:
        """Validate the complete frame schedule.

        Returns
        -------
        Self
            Composition with reachable annotations and supported entry ramps.

        Raises
        ------
        ValueError
            Duration exceeds six hours, identities repeat, transitions are too
            short, or an annotation lies beyond the terminal frame.
        """
        total = sum(scene.duration_frames for scene in self.scenes)
        if total > self.sample_rate_hz * 6 * 3600:
            raise ValueError("timeline exceeds six hours")
        ids = [scene.id for scene in self.scenes] + [marker.id for marker in self.markers]
        if len(set(ids)) != len(ids):
            raise ValueError("timeline identities must be unique")
        minimum = self.sample_rate_hz // 50
        if any(scene.transition_frames < minimum for scene in self.scenes):
            raise ValueError("scene transitions must span at least 20 ms")
        if any(marker.frame > total for marker in self.markers):
            raise ValueError("annotation exceeds timeline duration")
        return self


def timeline_content_json(content: StudioTimelineContent) -> str:
    """Serialize canonical UTF-8 timeline content.

    Parameters
    ----------
    content : StudioTimelineContent
        Validated composition to retain or export.

    Returns
    -------
    str
        Sorted, compact JSON preserving non-ASCII text and authored values.

    Raises
    ------
    ValueError
        Canonical UTF-8 content exceeds the 65536-byte portable budget.
    """
    text = json.dumps(
        content.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    if len(text.encode("utf-8")) > 65_536:
        raise ValueError("timeline exceeds portable content byte budget")
    return text


class PortableStudioTimeline(BaseModel):
    """Exact v2 content and its integrity envelope.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    schema_version : Literal['fluctara.studio-export.v2']
        Matching export identifier, fluctara.studio-export.v2.
    content_json : str
        Exact canonical UTF-8 timeline text without account authority.
    sha256 : str
        Lowercase hexadecimal SHA-256 of that exact text.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    schema_version: Literal["fluctara.studio-export.v2"] = "fluctara.studio-export.v2"
    content_json: str = Field(min_length=1, max_length=65_536)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_content(self) -> Self:
        """Verify portable integrity before accepting retained content.

        Returns
        -------
        Self
            Envelope whose supported content matches its digest and canonical text.

        Raises
        ------
        ValueError
            Digest, schema, canonical form or portable byte budget is invalid.
        """
        if hashlib.sha256(self.content_json.encode("utf-8")).hexdigest() != self.sha256:
            raise ValueError("timeline content digest mismatch")
        if timeline_content_json(self.content()) != self.content_json:
            raise ValueError("timeline content must be canonical JSON")
        return self

    @classmethod
    def from_content(cls, content: StudioTimelineContent) -> Self:
        """Freeze content without embedding owner or mutable-head authority.

        Parameters
        ----------
        content : StudioTimelineContent
            Validated composition to export.

        Returns
        -------
        Self
            Matching version-two envelope containing canonical text and its digest.

        Notes
        -----
        ``ValueError`` — Canonical content exceeds the portable byte budget.
        """
        text = timeline_content_json(content)
        return cls(content_json=text, sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())

    def content(self) -> StudioTimelineContent:
        """Decode content using the strict supported timeline schema.

        Returns
        -------
        StudioTimelineContent
            Validated independent carrier composition.

        Notes
        -----
        ``ValueError`` — JSON is malformed or violates the supported content schema.
        """
        return StudioTimelineContent.model_validate_json(self.content_json)
