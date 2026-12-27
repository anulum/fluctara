# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable actual listening-session API runtime
"""Serve real audio, compiled session, stream, progress and history routes for Chain C2."""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import secrets
import socket
import sys
from collections.abc import Callable, MutableMapping, Sequence
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from fluctara.db.engine import sqlite_url_for_path

DEFAULT_API_PORT = 8819
DEFAULT_APP_ORIGIN = "http://localhost:3119"
COMPILED_SESSION_DURATION_S = 70
PLAYBACK_TEMPLATE_ID = "instant_calm"
PLAYBACK_ASSET_ID = "template.instant-calm"
CANDIDATE_ID = "candidate.audio"
CANDIDATE_DISPLAY_NAME = "Calibrated audio — Instant Calm"
PROGRAMME_ID = "programme.focus"
PROGRAMME_VERSION = "1.0.0"

_REQUIRED_ENGINE_SYMBOLS = (
    "RustBinauralGenerator",
    "RustNoiseGenerator",
    "RustMultiCarrierMixer",
)


def validate_app_origin(raw: str) -> tuple[str, str]:
    """Validate the loopback browser origin used for CORS and same-origin cookies.

    Parameters
    ----------
    raw : str
        Browser origin such as ``http://localhost:3119``.

    Returns
    -------
    tuple[str, str]
        Canonical origin and comma-separated CORS origins including loopback IP.

    Raises
    ------
    ValueError
        The origin is malformed, carries a path or credentials, or is not a
        ``localhost`` origin.
    """
    normalised = raw.strip().rstrip("/")
    parsed = urlsplit(normalised)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("app origin contains an invalid port") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("app origin must be an absolute http(s) origin without a path")
    if parsed.hostname.lower() != "localhost":
        raise ValueError("listening-session runtime requires a localhost origin")
    cors_entries = [normalised]
    loopback = (
        f"{parsed.scheme}://127.0.0.1:{port}"
        if port is not None
        else f"{parsed.scheme}://127.0.0.1"
    )
    if loopback not in cors_entries:
        cors_entries.append(loopback)
    return normalised, ",".join(cors_entries)


def assert_native_engine_available(
    *,
    find_spec_fn: Callable[[str], object | None] = importlib.util.find_spec,
    import_module_fn: Callable[[str], object] = importlib.import_module,
) -> dict[str, Any]:
    """Verify the compiled PyO3 audio engine is installed and active.

    Raises
    ------
    RuntimeError
        If ``fluctara_engine`` is absent, lacks the required compiled audio
        generators, or the audio synthesizer failed to enable its Rust path.
    """
    if find_spec_fn("fluctara_engine") is None:
        raise RuntimeError(
            "fluctara_engine is not installed; build with: "
            "maturin develop --release --locked -m fluctara-rs/crates/fluctara-python/Cargo.toml"
        )
    engine = import_module_fn("fluctara_engine")
    missing = [
        name for name in _REQUIRED_ENGINE_SYMBOLS if not callable(getattr(engine, name, None))
    ]
    if missing:
        raise RuntimeError(
            "fluctara_engine is missing required native audio symbols "
            f"({', '.join(missing)}); rebuild the extension"
        )
    synth = import_module_fn("fluctara.audio.synthesizer")
    if not bool(getattr(synth, "_HAS_RUST", False)):
        raise RuntimeError("fluctara.audio.synthesizer._HAS_RUST is false")
    return {
        "has_rust": True,
        "module": "fluctara_engine",
        "symbols": list(_REQUIRED_ENGINE_SYMBOLS),
    }


def _seed_listening_accounts(repo_root: Path, auth_secret: str) -> dict[str, Any]:
    """Seed verified listener and bystander accounts with a real compiled audio setup.

    The listener starts with zero listening admissions, zero delivery receipts,
    zero session history records and zero reward progress so every session
    artefact verified by Chain C2 is created live by the browser flow.
    """
    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.context.contracts import ContextEventCreate, ContextFieldInput, ContextValueState
    from fluctara.context.policy import CONTEXT_SCHEMA_VERSION
    from fluctara.context.store import ContextProfileStore
    from fluctara.contracts.capability import CapabilityDescriptor
    from fluctara.contracts.programme_catalogue import (
        EvidenceCeiling,
        ProgrammeCreate,
        ProgrammeLifecycle,
        ProgrammeVersionCreate,
        ProgrammeVersionTransition,
    )
    from fluctara.contracts.protocol_package import (
        LegacyProtocolPackageV0,
        migrate_protocol_package_v0,
    )
    from fluctara.contracts.qualification import (
        QualificationClaim,
        QualificationClaimCreate,
        QualificationStatus,
        QualificationTransitionRequest,
    )
    from fluctara.db.engine import get_session
    from fluctara.devices.capability import CapabilityDiscoveryService
    from fluctara.personalization.constraint_candidate_store import (
        PLAYBACK_TEMPLATE_MEDIA_TYPE,
        ConstraintCandidateStore,
    )
    from fluctara.personalization.constraint_contracts import (
        ConstraintCandidate,
        ConstraintCandidateRegistration,
    )
    from fluctara.platform.auth import create_token
    from fluctara.platform.user_store_provider import get_user_store
    from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, notice_version_for
    from fluctara.profiles.contracts import (
        ProfileFieldInput,
        ProfileRevisionCreate,
        ProfileValueState,
    )
    from fluctara.profiles.policy import PROFILE_SCHEMA_VERSION
    from fluctara.profiles.store import BodyProfileStore
    from fluctara.programmes.store import ProgrammeStore
    from fluctara.protocols.templates import protocol_template_sha256
    from fluctara.qualification.registry import QualificationRegistry
    from tests.qualification_support import current_evidence

    users = get_user_store()
    listener_password = secrets.token_urlsafe(32)
    listener = users.create_user(
        "c2-listener@fluctara.test",
        "Chain C2 Listener",
        listener_password,
        email_verified=True,
    )
    bystander_password = secrets.token_urlsafe(32)
    bystander = users.create_user(
        "c2-bystander@fluctara.test",
        "Chain C2 Bystander",
        bystander_password,
        email_verified=True,
    )

    examples = cast(
        dict[str, Any],
        json.loads(
            (repo_root / "tests" / "fixtures" / "protocol_package_v1_examples.json").read_text(
                encoding="utf-8"
            )
        ),
    )
    duration_ns = COMPILED_SESSION_DURATION_S * 1_000_000_000
    package_payload = deepcopy(examples["legacy_v0"])
    package_payload["ir_template"]["timing"]["duration_ns"] = duration_ns
    package_payload["ir_template"]["channels"][0]["segments"][0]["duration_ns"] = duration_ns
    package_payload["assets"] = [
        {
            "asset_id": PLAYBACK_ASSET_ID,
            "media_type": PLAYBACK_TEMPLATE_MEDIA_TYPE,
            "sha256": protocol_template_sha256(PLAYBACK_TEMPLATE_ID),
            "size_bytes": 1,
        }
    ]
    package = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(package_payload))

    capability_payload = deepcopy(examples["capability"])
    capability_payload["channels"][0]["calibration"] = {
        "state": "current",
        "calibration_id": "cal-audio-1",
        "observed_at_ns": 1,
        "expires_at_ns": 9_000_000_000_000_000,
        "authority": "measured",
        "source_ref": "chains-c2-audio-calibration",
    }
    capability = CapabilityDescriptor.model_validate(capability_payload)
    source_claim = QualificationClaim.model_validate(examples["qualification"])
    now = datetime.now(UTC).replace(microsecond=0)

    rights = get_rights_store()
    for purpose in ("PUR-PERSONALISE", "PUR-DEVICE"):
        rights.record_grant(
            listener.id,
            purpose,
            notice_version_for(purpose),
            granted=True,
            decision_code="user.choice",
            policy_region="ch",
            decision_source="user.choice",
            expires_at=(now + timedelta(days=365)).isoformat(),
        )

    db = get_session()
    try:
        programmes = ProgrammeStore(db)
        programmes.create_programme(
            listener.id,
            listener.id,
            ProgrammeCreate(
                idempotency_key="c2-programme-create",
                programme_id=PROGRAMME_ID,
                slug="c2-listening-focus",
                title="Chain C2 Listening Focus",
            ),
        )
        programmes.create_version(
            listener.id,
            listener.id,
            PROGRAMME_ID,
            ProgrammeVersionCreate(
                idempotency_key="c2-programme-version",
                expected_revision=1,
                version=PROGRAMME_VERSION,
                name="Chain C2 Listening Focus",
                description="Audio listening session programme for real action chain C2.",
                locales=("en-US",),
                compatibility=(f"package-sha256:{package.package_sha256}",),
                evidence_ceiling=EvidenceCeiling.WELLNESS_NON_DIAGNOSTIC,
            ),
        )
        programmes.transition_version(
            listener.id,
            listener.id,
            PROGRAMME_ID,
            PROGRAMME_VERSION,
            ProgrammeVersionTransition(
                idempotency_key="c2-programme-active",
                expected_revision=2,
                target=ProgrammeLifecycle.ACTIVE,
                reason="chain C2 real listening activation",
            ),
        )

        CapabilityDiscoveryService(db).record_descriptor(listener.id, capability)

        qualifications = QualificationRegistry(db)
        draft = qualifications.create_claim(
            listener.id,
            listener.id,
            QualificationClaimCreate(
                qualification_id="qualification.audio.1",
                target=source_claim.target,
                evidence=current_evidence(source_claim, now),
                limitations=(),
                expires_at=now + timedelta(days=30),
            ),
        )
        review = qualifications.transition(
            listener.id,
            listener.id,
            draft.qualification_id,
            QualificationTransitionRequest(
                expected_version=1,
                target_status=QualificationStatus.UNDER_REVIEW,
                reason_code="c2.audio.review",
                evidence_ids=tuple(item.evidence_id for item in source_claim.evidence),
            ),
        )
        qualifications.transition(
            listener.id,
            listener.id,
            draft.qualification_id,
            QualificationTransitionRequest(
                expected_version=review.version,
                target_status=QualificationStatus.QUALIFIED,
                reason_code="c2.audio.qualified",
                evidence_ids=tuple(item.evidence_id for item in source_claim.evidence),
            ),
        )

        ConstraintCandidateStore(db).register(
            listener.id,
            ConstraintCandidateRegistration(
                idempotency_key="c2-candidate-audio",
                display_name=CANDIDATE_DISPLAY_NAME,
                candidate=ConstraintCandidate(
                    candidate_id=CANDIDATE_ID,
                    programme_id=PROGRAMME_ID,
                    programme_version=PROGRAMME_VERSION,
                    qualification_id="qualification.audio.1",
                    package=package,
                ),
                playback_template_id=PLAYBACK_TEMPLATE_ID,
                playback_asset_id=PLAYBACK_ASSET_ID,
            ),
        )

        BodyProfileStore(db).append(
            listener.id,
            ProfileRevisionCreate(
                idempotency_key="c2-listener-profile-rev1",
                expected_revision=0,
                schema_version=PROFILE_SCHEMA_VERSION,
                notice_version=notice_version_for("PUR-PERSONALISE"),
                purpose_id="PUR-PERSONALISE",
                fields=(
                    ProfileFieldInput(
                        field_id="FLD-PREF-INTENSITY",
                        state=ProfileValueState.VALUE,
                        value="conservative",
                        provenance="self_report",
                        measurement_method=None,
                        confidence="declared",
                        effective_at=now,
                        expires_at=now + timedelta(hours=12),
                        correction_of_revision=None,
                    ),
                ),
            ),
        )

        ContextProfileStore(db).append(
            listener.id,
            ContextEventCreate(
                idempotency_key="c2-listener-context-rev1",
                expected_revision=0,
                schema_version=CONTEXT_SCHEMA_VERSION,
                notice_version=PURPOSE_REGISTRY_VERSION,
                fields=(
                    ContextFieldInput(
                        field_id="CTX-ACTIVITY",
                        state=ContextValueState.VALUE,
                        value="resting",
                        source="self_report",
                        quality="declared",
                        observed_at=now,
                        expires_at=now + timedelta(minutes=30),
                        uncertainty=0.1,
                        method=None,
                        frame_id=None,
                    ),
                    ContextFieldInput(
                        field_id="CTX-SELF-REPORT",
                        state=ContextValueState.VALUE,
                        value="ready",
                        source="self_report",
                        quality="declared",
                        observed_at=now,
                        expires_at=now + timedelta(minutes=30),
                        uncertainty=0.1,
                        method=None,
                        frame_id=None,
                    ),
                    ContextFieldInput(
                        field_id="CTX-SENSOR-QUALITY",
                        state=ContextValueState.VALUE,
                        value="good",
                        source="device_import",
                        quality="measured_with_quality",
                        observed_at=now,
                        expires_at=now + timedelta(minutes=30),
                        uncertainty=0.1,
                        method="c2-audio-preflight",
                        frame_id="c2-frame-1",
                    ),
                ),
            ),
        )
    finally:
        db.close()

    return {
        "candidate": {
            "candidate_id": CANDIDATE_ID,
            "display_name": CANDIDATE_DISPLAY_NAME,
            "programme_id": PROGRAMME_ID,
            "programme_version": PROGRAMME_VERSION,
            "playback_template_id": PLAYBACK_TEMPLATE_ID,
            "duration_s": COMPILED_SESSION_DURATION_S,
        },
        "listener": {
            "token": create_token(listener.id, auth_secret),
            "csrf": secrets.token_urlsafe(32),
            "password": listener_password,
            "user": {
                "id": listener.id,
                "email": listener.email,
                "display_name": listener.display_name,
            },
        },
        "bystander": {
            "token": create_token(bystander.id, auth_secret),
            "csrf": secrets.token_urlsafe(32),
            "password": bystander_password,
            "user": {
                "id": bystander.id,
                "email": bystander.email,
                "display_name": bystander.display_name,
            },
        },
    }


def configure_runtime_environment(
    temp: Path,
    *,
    auth_secret: str,
    app_origin: str,
    cors_origins: str,
    env: MutableMapping[str, str] | None = None,
) -> dict[str, str]:
    """Strip inherited provider/telemetry/store vars and apply C2 store paths.

    Parameters
    ----------
    temp : Path
        Private temporary directory owned by ``disposable_runtime``.
    auth_secret : str
        Ephemeral signing secret generated for this runtime instance.
    app_origin : str
        Validated ``localhost`` browser origin.
    cors_origins : str
        Comma-separated CORS allowlist derived from ``app_origin``.
    env : MutableMapping[str, str] | None, optional
        Environment mapping to isolate; mutates ``os.environ`` when omitted.

    Returns
    -------
    dict[str, str]
        Mapping of disposable store paths and stream cache directory under ``temp``.
    """
    from tests.e2e.disposable_runtime import isolate_runtime_environment

    target = os.environ if env is None else env
    stream_cache_dir = temp / "stream_cache"
    stream_cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    stores = {
        "auth_db": str(temp / "auth.db"),
        "runtime_db": str(temp / "runtime.db"),
        "billing_db": str(temp / "billing.db"),
        "rights_db": str(temp / "rights.db"),
        "delivery_db": str(temp / "delivery.db"),
        "mail_db": str(temp / "mail.db"),
        "stream_cache_dir": str(stream_cache_dir),
    }
    isolate_runtime_environment(
        target,
        {
            "FLUCTARA_AUTH_SECRET": auth_secret,
            "FLUCTARA_PRODUCTION": "false",
            "FLUCTARA_AUTH_DB_PATH": stores["auth_db"],
            "FLUCTARA_DB_PATH": stores["runtime_db"],
            "FLUCTARA_DB_URL": sqlite_url_for_path(stores["runtime_db"]),
            "FLUCTARA_BILLING_DB_PATH": stores["billing_db"],
            "FLUCTARA_RIGHTS_DB_PATH": stores["rights_db"],
            "FLUCTARA_DELIVERY_DB_PATH": stores["delivery_db"],
            "FLUCTARA_MAIL_DB_PATH": stores["mail_db"],
            "FLUCTARA_STREAM_CACHE_DIR": stores["stream_cache_dir"],
            "FLUCTARA_EVIDENCE_GRAPH_DB_PATH": str(temp / "evidence-graph.db"),
            "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH": str(temp / "claim-lifecycle.db"),
            "FLUCTARA_PHI_ENCRYPTION_KEY": secrets.token_urlsafe(48),
            "FLUCTARA_APP_BASE_URL": app_origin,
            "FLUCTARA_CORS_ORIGINS": cors_origins,
            "FLUCTARA_MAIL_TRANSPORT": "sink",
            "FLUCTARA_CAPABILITY_POLICY_MODE": "current",
            "FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT": "2026-01-01T00:00:00Z",
            "FLUCTARA_AUDIO_RENDER_WORKERS": "1",
            "FLUCTARA_AUDIO_RENDER_WAIT_SECONDS": "2",
            "FLUCTARA_AUTH_RATE_LIMIT_REQUESTS": "100",
        },
    )
    return stores


def main(argv: Sequence[str] | None = None) -> None:
    """Serve the disposable real backend for the C2 listening-session chain.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Explicit CLI arguments; reads ``sys.argv[1:]`` when omitted.

    Raises
    ------
    SystemExit
        Exits with code ``2`` when the state path already exists, when
        ``--app-origin`` is invalid, or when ``fluctara_engine`` is unavailable.
    """
    repo_root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(repo_root))
    from tests.e2e.disposable_runtime import disposable_runtime

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=DEFAULT_API_PORT)
    parser.add_argument("--app-origin", type=str, default=DEFAULT_APP_ORIGIN)
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        app_origin, cors_origins = validate_app_origin(args.app_origin)
    except ValueError as exc:
        print(f"Refusing to start listening-session runtime: {exc}.", file=sys.stderr)
        raise SystemExit(2) from None

    try:
        native_engine = assert_native_engine_available()
    except RuntimeError as exc:
        print(f"Refusing to start listening-session runtime: {exc}.", file=sys.stderr)
        raise SystemExit(2) from None

    args.state.parent.mkdir(parents=True, exist_ok=True)
    try:
        with (
            socket.socket() as listener_socket,
            disposable_runtime(args.state, prefix="listening-session-real-") as (temp, state),
        ):
            # Bind before the ASGI lifespan starts background work against these stores.
            listener_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener_socket.bind(("127.0.0.1", args.port))
            bound_port = int(listener_socket.getsockname()[1])

            auth_secret = secrets.token_urlsafe(48)
            stores = configure_runtime_environment(
                temp,
                auth_secret=auth_secret,
                app_origin=app_origin,
                cors_origins=cors_origins,
            )

            import uvicorn

            from fluctara.db.engine import get_engine
            from fluctara.server import create_app

            get_engine()
            seeded = _seed_listening_accounts(repo_root, auth_secret)
            payload = {
                "api_url": f"http://127.0.0.1:{bound_port}",
                "app_origin": app_origin,
                "native_engine": native_engine,
                "stores": stores,
                **seeded,
            }
            json.dump(payload, state)
            state.flush()

            config = uvicorn.Config(
                create_app(),
                host="127.0.0.1",
                port=bound_port,
                log_level="warning",
            )
            uvicorn.Server(config).run(sockets=[listener_socket])
    except FileExistsError:
        print(
            f"Refusing to start listening-session runtime: state file already exists at "
            f"{args.state}. A previous run may have crashed without cleanup; inspect and "
            "remove the leftover file before retrying.",
            file=sys.stderr,
        )
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
