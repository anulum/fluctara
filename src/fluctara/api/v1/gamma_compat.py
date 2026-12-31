# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — 40 Hz Gamma Stimulation Compatibility
"""In-process 40 Hz gamma (GENUS) stimulation compatibility service for ``/api/v2/gamma``.

Exposes presets, a safety/contraindication check, and one live stimulation
session with pause/resume/stop lifecycle plus a bounded completed-session
history. One service instance is held per token subject (``_get_gamma_service``)
so no tenant can read, drive, or overwrite another's session.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field

from fluctara.api.retention import checked
from fluctara.api.v1.genus import GENUS_PROTOCOL
from fluctara.protocols.generator import ClinicalProtocolGenerator, GammaConfig

_GAMMA_PRESETS: dict[str, dict[str, Any]] = {
    "genus_40hz": {
        "id": "genus_40hz",
        "name": GENUS_PROTOCOL["name"],
        "frequency_hz": 40.0,
        "duration_min": 60,
        "modality": "audio_visual",
        "audio_method": "combined",
        "visual_pattern": "square_flicker",
        "carrier_frequency": 250.0,
        "modulation_depth": 0.8,
        "include_binaural": True,
        "include_visual": True,
        "description": GENUS_PROTOCOL["description"],
        "contraindications": GENUS_PROTOCOL["contraindications"],
    },
    "genus_audio_only": {
        "id": "genus_audio_only",
        "name": "GENUS Audio-Only",
        "frequency_hz": 40.0,
        "duration_min": 45,
        "modality": "audio_only",
        "audio_method": "combined",
        "visual_pattern": None,
        "carrier_frequency": 220.0,
        "modulation_depth": 0.7,
        "include_binaural": True,
        "include_visual": False,
        "description": "Audio-dominant 40 Hz gamma stimulation without photic input.",
        "contraindications": ["severe hearing impairment"],
    },
    "genus_gentle_visual": {
        "id": "genus_gentle_visual",
        "name": "GENUS Gentle Visual",
        "frequency_hz": 40.0,
        "duration_min": 30,
        "modality": "audio_visual",
        "audio_method": "binaural",
        "visual_pattern": "soft_pulse",
        "carrier_frequency": 180.0,
        "modulation_depth": 0.6,
        "include_binaural": True,
        "include_visual": True,
        "description": "Shorter, lower-intensity gamma session for cautious onboarding.",
        "contraindications": GENUS_PROTOCOL["contraindications"],
    },
}

_GAMMA_AUDIO_METHODS: tuple[dict[str, str], ...] = (
    {"id": "binaural", "name": "Binaural Beats"},
    {"id": "isochronic", "name": "Isochronic Pulses"},
    {"id": "combined", "name": "Combined Binaural + Isochronic"},
)

_GAMMA_VISUAL_PATTERNS: tuple[dict[str, str], ...] = (
    {"id": "square_flicker", "name": "Square Flicker"},
    {"id": "soft_pulse", "name": "Soft Pulse"},
    {"id": "mandala", "name": "Mandala Bloom"},
    {"id": "radial_wave", "name": "Radial Wave"},
)


def _now() -> datetime:
    return datetime.now(UTC)


def _coerce_numeric_config(config: dict[str, Any]) -> None:
    """Coerce client-supplied numeric config fields, answering 400 on a bad value.

    ``custom_config`` is ``dict[str, Any]`` and merged into the resolved config
    verbatim, so a non-numeric value on a field later passed to ``float(...)`` or
    ``min(...)`` used to raise and surface as a 500. Coerce at the merge boundary
    instead; a numeric string is still accepted. ``duration_min`` is validated but
    keeps an int the client sent, since the response echoes it as minutes.
    ``float()`` accepts JSON ``NaN``/``Infinity`` without raising, so the except
    guards alone fail open — a NaN ``frequency_hz`` used to pass the ``> 45.0``
    safety gate (every comparison with NaN is False) and reach the engine.
    ``frequency_hz`` must also be positive: the session preview is synthesised at it.
    A JSON boolean is refused as not numeric, though ``float(True)`` would give 1.0.
    """
    for key in ("frequency_hz", "carrier_frequency", "modulation_depth"):
        if key in config:
            if isinstance(config[key], bool):
                raise HTTPException(400, f"custom_config[{key!r}] must be numeric")
            try:
                config[key] = float(config[key])
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, f"custom_config[{key!r}] must be numeric") from exc
            if not math.isfinite(config[key]):
                raise HTTPException(400, f"custom_config[{key!r}] must be finite")
    if "frequency_hz" in config and config["frequency_hz"] <= 0.0:
        raise HTTPException(400, "custom_config['frequency_hz'] must be positive")
    if "duration_min" in config:
        raw = config["duration_min"]
        if isinstance(raw, bool):
            raise HTTPException(400, "custom_config['duration_min'] must be numeric")
        if isinstance(raw, (int, float)):
            minutes = float(raw)
        else:
            try:
                minutes = float(raw)
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "custom_config['duration_min'] must be numeric") from exc
            config["duration_min"] = int(minutes) if minutes.is_integer() else minutes
        if not math.isfinite(minutes):
            raise HTTPException(400, "custom_config['duration_min'] must be finite")


@dataclass
class GammaSessionRecord:
    """In-memory state record for an active or completed 40 Hz gamma session."""

    session_id: str
    preset_id: str
    config: dict[str, Any]
    started_at: datetime
    paused_at: datetime | None = None
    paused_total_s: float = 0.0
    status: str = "active"
    updates: int = 0
    engine: ClinicalProtocolGenerator = field(
        default_factory=ClinicalProtocolGenerator, repr=False, compare=False
    )


class GammaCompatibilityService:
    """Thread-safe per-account 40 Hz gamma stimulation compatibility service."""

    def __init__(self) -> None:
        """Prepare isolated account state for gamma stimulation sessions."""
        self._lock = RLock()
        self._active_session: GammaSessionRecord | None = None
        self._history: list[dict[str, Any]] = []

    def get_presets(self) -> list[dict[str, Any]]:
        """Return copies of all built-in 40 Hz gamma presets."""
        return [dict(value) for value in _GAMMA_PRESETS.values()]

    def get_preset_config(self, preset_id: str) -> dict[str, Any] | None:
        """Return a copy of one preset configuration by identifier, else ``None``."""
        preset = _GAMMA_PRESETS.get(preset_id)
        return dict(preset) if preset else None

    @staticmethod
    def get_modalities() -> list[dict[str, str]]:
        """Return the supported gamma stimulation modalities."""
        return [
            {"id": "audio_only", "name": "Audio Only"},
            {"id": "audio_visual", "name": "Audio + Visual"},
            {"id": "multimodal", "name": "Multimodal"},
        ]

    @staticmethod
    def get_audio_methods() -> list[dict[str, str]]:
        """Return the available gamma audio synthesis methods."""
        return [dict(item) for item in _GAMMA_AUDIO_METHODS]

    @staticmethod
    def get_visual_patterns() -> list[dict[str, str]]:
        """Return the available gamma visual flicker patterns."""
        return [dict(item) for item in _GAMMA_VISUAL_PATTERNS]

    @staticmethod
    def get_contraindication_list() -> list[str]:
        """Return the GENUS protocol contraindication list."""
        contras = GENUS_PROTOCOL.get("contraindications", [])
        if isinstance(contras, list):
            return [str(item) for item in contras]
        return []

    def check_safety(
        self,
        preset_id: str | None = None,
        custom_config: dict[str, Any] | None = None,
        user_conditions: list[str] | None = None,
    ) -> dict[str, Any]:
        """Evaluate contraindications and supervision warnings for a gamma configuration."""
        config = self._resolve_config(preset_id, custom_config)
        conditions = {condition.strip().lower() for condition in (user_conditions or [])}
        contraindications = {item.lower() for item in config.get("contraindications", [])}
        blocked = sorted(conditions & contraindications)

        warnings: list[str] = []
        if config.get("include_visual") and blocked:
            warnings.append(
                "Visual gamma stimulation is contraindicated for the supplied conditions."
            )
        if config.get("duration_min", 60) > 60:
            warnings.append("Sessions above 60 minutes should be clinically supervised.")
        if float(config.get("frequency_hz", 40.0)) > 45.0:
            warnings.append("Frequencies above 45 Hz are outside the GENUS evidence base.")

        return {
            "safe": not blocked,
            "blocked_conditions": blocked,
            "warnings": warnings,
            "preset_id": config.get("id", preset_id or "custom"),
            "recommended_max_duration_minutes": 30 if blocked else min(60, config["duration_min"]),
            "checked_conditions": sorted(conditions),
        }

    def start_session(
        self,
        preset_id: str | None = None,
        custom_config: dict[str, Any] | None = None,
        user_conditions: list[str] | None = None,
    ) -> dict[str, Any]:
        """Start an in-process gamma session after passing the safety check."""
        with self._lock:
            config = self._resolve_config(preset_id, custom_config)
            safety = self.check_safety(preset_id, custom_config, user_conditions)
            if not safety["safe"]:
                return {
                    "success": False,
                    "error": "Gamma session blocked by contraindication check",
                    "safety": safety,
                }

            # The generator keeps every session it starts. Give it this session's lifetime.
            checked(config)
            engine = ClinicalProtocolGenerator()
            core_session = engine.start_session("gamma", config)
            session = GammaSessionRecord(
                session_id=core_session.session_id,
                preset_id=config["id"],
                config=config,
                started_at=_now(),
                engine=engine,
            )
            preview = engine.generate_gamma(
                10.0,
                GammaConfig(
                    frequency=float(config["frequency_hz"]),
                    carrier_frequency=float(config["carrier_frequency"]),
                    modulation_depth=float(config["modulation_depth"]),
                    include_binaural=bool(config["include_binaural"]),
                ),
            )
            self._active_session = session
            return {
                "success": True,
                "session_id": core_session.session_id,
                "preset_id": config["id"],
                "config": config,
                "preview": preview,
                "safety": safety,
            }

    def get_current_state(self) -> dict[str, Any] | None:
        """Return the active gamma session state payload, or ``None`` if idle."""
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            return self._state_payload(session)

    def update_session(self) -> dict[str, Any] | None:
        """Increment the active session update counter and return its state, else ``None``."""
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            session.updates += 1
            return self._state_payload(session)

    def pause_session(self) -> dict[str, Any]:
        """Pause the active gamma session idempotently."""
        with self._lock:
            session = self._require_session()
            if session.status == "paused":
                return {"success": True, "session_id": session.session_id, "status": "paused"}
            session.status = "paused"
            session.paused_at = _now()
            return {"success": True, "session_id": session.session_id, "status": "paused"}

    def resume_session(self) -> dict[str, Any]:
        """Resume a paused gamma session and accumulate elapsed pause duration."""
        with self._lock:
            session = self._require_session()
            if session.status != "paused":
                return {"success": True, "session_id": session.session_id, "status": session.status}
            if session.paused_at is not None:
                session.paused_total_s += (_now() - session.paused_at).total_seconds()
            session.paused_at = None
            session.status = "active"
            return {"success": True, "session_id": session.session_id, "status": "active"}

    def stop_session(self) -> dict[str, Any]:
        """Stop the active gamma session and record its summary in bounded history."""
        with self._lock:
            session = self._require_session()
            if session.paused_at is not None:
                session.paused_total_s += (_now() - session.paused_at).total_seconds()
                session.paused_at = None
            session.status = "completed"
            session.engine.stop_session(session.session_id)
            payload = self._state_payload(session)
            payload.update({"success": True, "status": "completed"})
            self._history.insert(0, payload)
            self._history = self._history[:50]
            self._active_session = None
            return payload

    def get_visual_frame(self, timestamp: float | None = None) -> dict[str, Any] | None:
        """Compute the visual flicker phase and brightness for the active gamma session."""
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            elapsed = timestamp if timestamp is not None else self._elapsed_seconds(session)
            phase = (elapsed * float(session.config["frequency_hz"])) % 1.0
            brightness = round(0.5 + 0.5 * math.sin(2 * math.pi * phase), 3)
            return {
                "pattern": session.config.get("visual_pattern"),
                "frequency_hz": session.config["frequency_hz"],
                "phase": round(phase, 3),
                "brightness": brightness,
            }

    def get_audio_parameters(self) -> dict[str, Any] | None:
        """Return the active gamma session audio synthesis parameters, else ``None``."""
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            return {
                "carrier_frequency_hz": session.config["carrier_frequency"],
                "beat_frequency_hz": session.config["frequency_hz"],
                "audio_method": session.config["audio_method"],
                "include_binaural": session.config["include_binaural"],
                "modulation_depth": session.config["modulation_depth"],
            }

    def get_session_history(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return up to ``limit`` most recent completed gamma session summaries."""
        with self._lock:
            return [dict(item) for item in self._history[:limit]]

    def _resolve_config(
        self, preset_id: str | None, custom_config: dict[str, Any] | None
    ) -> dict[str, Any]:
        if preset_id:
            preset = self.get_preset_config(preset_id)
            if preset is None:
                raise HTTPException(status_code=404, detail=f"Preset not found: {preset_id}")
            return preset

        config = dict(_GAMMA_PRESETS["genus_40hz"])
        if custom_config:
            config.update(custom_config)
            _coerce_numeric_config(config)
        config.setdefault("id", "custom")
        config.setdefault("name", "Custom Gamma Session")
        config.setdefault("frequency_hz", 40.0)
        config.setdefault("duration_min", 60)
        config.setdefault("audio_method", "combined")
        config.setdefault("visual_pattern", "square_flicker")
        config.setdefault("carrier_frequency", 250.0)
        config.setdefault("modulation_depth", 0.8)
        config.setdefault("include_binaural", True)
        config.setdefault("include_visual", True)
        config.setdefault("contraindications", GENUS_PROTOCOL["contraindications"])
        return config

    def _require_session(self) -> GammaSessionRecord:
        if self._active_session is None:
            raise HTTPException(status_code=400, detail="No active gamma session")
        return self._active_session

    def _elapsed_seconds(self, session: GammaSessionRecord) -> float:
        elapsed = (_now() - session.started_at).total_seconds() - session.paused_total_s
        if session.paused_at is not None:
            elapsed -= (_now() - session.paused_at).total_seconds()
        return max(0.0, elapsed)

    def _state_payload(self, session: GammaSessionRecord) -> dict[str, Any]:
        elapsed = self._elapsed_seconds(session)
        duration_seconds = float(session.config["duration_min"]) * 60.0
        progress = min(100.0, (elapsed / duration_seconds) * 100.0) if duration_seconds else 0.0
        return {
            "session_id": session.session_id,
            "preset_id": session.preset_id,
            "status": session.status,
            "elapsed_seconds": round(elapsed, 2),
            "progress_pct": round(progress, 2),
            "frequency_hz": session.config["frequency_hz"],
            "include_visual": session.config["include_visual"],
            "audio_method": session.config["audio_method"],
            "updates": session.updates,
            "estimated_remaining_seconds": round(max(0.0, duration_seconds - elapsed), 2),
        }


class GammaSessionStartRequest(BaseModel):
    """Parameters for checking safety or starting a 40 Hz gamma session."""

    preset_id: str | None = Field(default=None, description="Gamma preset identifier")
    custom_config: dict[str, Any] | None = Field(default=None, description="Custom gamma config")
    user_conditions: list[str] | None = Field(
        default=None,
        description="Safety-relevant conditions",
    )


# One service per token subject; ``owner=None`` keeps a single shared legacy
# instance so direct/unit callers stay byte-unchanged.
_SERVICES_LOCK = RLock()
_gamma_services: dict[str | None, GammaCompatibilityService] = {}


def _get_gamma_service(owner: str | None = None) -> GammaCompatibilityService:
    with _SERVICES_LOCK:
        service = _gamma_services.get(owner)
        if service is None:
            service = GammaCompatibilityService()
            _gamma_services[owner] = service
        return service


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s process-memory gamma compatibility service instance."""
    with _SERVICES_LOCK:
        return int(_gamma_services.pop(user_id, None) is not None)
