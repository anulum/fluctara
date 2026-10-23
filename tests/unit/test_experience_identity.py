# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experience issuer and key rotation qualification
"""Exercise actual signatures, configured issuer pins and retained verification keys."""

import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fluctara.contracts.experience_bundle import ExperienceManifest
from fluctara.studio.experience_identity import (
    ExperienceIdentity,
    ExperienceIdentityUnavailable,
    ExperienceIssuerUntrusted,
)
from tests.unit.test_experience_bundle_contract import manifest_payload

ENV_KEYS = (
    "FLUCTARA_EXPERIENCE_TRUSTED_KEYS_JSON",
    "FLUCTARA_EXPERIENCE_KEY_ID",
    "FLUCTARA_EXPERIENCE_SIGNING_KEY_B64",
)
KEY_ID = "synthetic-experience-issuer"


def configured_identity(monkeypatch: pytest.MonkeyPatch) -> ExperienceIdentity:
    """Load a separate explicit synthetic signer through the real environment reader."""
    key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    monkeypatch.setenv(ENV_KEYS[0], json.dumps({KEY_ID: public}))
    monkeypatch.setenv(ENV_KEYS[1], KEY_ID)
    monkeypatch.setenv(ENV_KEYS[2], base64.b64encode(bytes(range(32))).decode())
    return ExperienceIdentity.from_environment()


def test_manifest_signing_and_read_only_rollback_retain_actual_issuer_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disabling signing preserves authenticated old files under retained public keys."""
    signer = configured_identity(monkeypatch)
    manifest = ExperienceManifest.model_validate_json(json.dumps(manifest_payload()))
    envelope = signer.sign(manifest)
    assert signer.verify(envelope) == manifest
    monkeypatch.delenv(ENV_KEYS[1])
    monkeypatch.delenv(ENV_KEYS[2])
    verifier = ExperienceIdentity.from_environment()
    assert verifier.verify(envelope) == manifest
    with pytest.raises(ExperienceIdentityUnavailable, match="signing is unavailable"):
        verifier.sign(manifest)


@pytest.mark.parametrize("raw", ["{}", "{}" + " " * 16382])
def test_empty_configuration_never_enables_signing_or_embedded_key_trust(
    monkeypatch: pytest.MonkeyPatch,
    raw: str,
) -> None:
    """An authentic self-signed file cannot enroll its own key at the receiving installation."""
    signer = configured_identity(monkeypatch)
    manifest = ExperienceManifest.model_validate_json(json.dumps(manifest_payload()))
    envelope = signer.sign(manifest)
    for key in ENV_KEYS:
        monkeypatch.delenv(key)
    monkeypatch.setenv(ENV_KEYS[0], raw)
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "synthetic-auth-is-not-a-file-issuer")
    receiver = ExperienceIdentity.from_environment()
    assert not receiver.trusted_keys
    with pytest.raises(ExperienceIssuerUntrusted, match="issuer is not trusted"):
        receiver.verify(envelope)
    with pytest.raises(ExperienceIdentityUnavailable):
        receiver.sign(manifest)


def test_rotation_retains_old_files_and_new_key_does_not_replace_old_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pin both real public keys explicitly before selecting a successor signer."""
    original = configured_identity(monkeypatch)
    manifest = ExperienceManifest.model_validate_json(json.dumps(manifest_payload()))
    old = original.sign(manifest)
    successor = Ed25519PrivateKey.from_private_bytes(bytes(reversed(range(32))))
    public = base64.b64encode(successor.public_key().public_bytes_raw()).decode()
    monkeypatch.setenv(ENV_KEYS[0], json.dumps(dict(original.trusted_keys) | {"successor": public}))
    monkeypatch.setenv(ENV_KEYS[1], "successor")
    monkeypatch.setenv(ENV_KEYS[2], base64.b64encode(bytes(reversed(range(32)))).decode())
    rotated = ExperienceIdentity.from_environment()
    new = rotated.sign(manifest)
    assert new.signature.key_id == "successor" and old.signature.key_id == KEY_ID
    assert rotated.verify(old) == rotated.verify(new) == manifest
    with pytest.raises(ExperienceIssuerUntrusted):
        original.verify(new)
    with pytest.raises(ExperienceIssuerUntrusted):
        ExperienceIdentity({KEY_ID: public}).verify(old)
    with pytest.raises(ExperienceIssuerUntrusted):
        ExperienceIdentity({KEY_ID: public}, KEY_ID, original.signer).sign(manifest)


def test_mutated_python_objects_still_pass_through_actual_wire_integrity_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A trusted issuer identity cannot authenticate altered content from model_copy."""
    identity = configured_identity(monkeypatch)
    manifest = ExperienceManifest.model_validate_json(json.dumps(manifest_payload()))
    envelope = identity.sign(manifest)
    changed = envelope.model_copy(update={"content_json": envelope.content_json + " "})
    with pytest.raises(ExperienceIssuerUntrusted, match="integrity could not be verified"):
        identity.verify(changed)


@pytest.mark.parametrize(
    "raw",
    [
        "[]",
        "{}" + " " * 16383,
        '{"issuer":123}',
        '{"issuer":"not base64"}',
        json.dumps({"issuer": base64.b64encode(bytes(31)).decode()}),
        json.dumps({"issuer": base64.b64encode(bytes(32)).decode()[:-2] + "B="}),
        json.dumps({str(i): base64.b64encode(bytes(32)).decode() for i in range(17)}),
    ],
)
def test_malformed_verifier_configuration_refuses_with_fixed_text(
    monkeypatch: pytest.MonkeyPatch,
    raw: str,
) -> None:
    """Refuse wrong JSON, sizes, types and noncanonical public-key encodings."""
    for name in ENV_KEYS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(ENV_KEYS[0], raw)
    with pytest.raises(ExperienceIdentityUnavailable) as failure:
        ExperienceIdentity.from_environment()
    assert str(failure.value) == "Experience signing or verifier configuration is unavailable"


@pytest.mark.parametrize(
    "selection", ["missing_id", "missing_key", "unknown_id", "wrong_key", "invalid_key"]
)
def test_incomplete_or_unpinned_signing_selection_cannot_issue_files(
    monkeypatch: pytest.MonkeyPatch,
    selection: str,
) -> None:
    """Require independently matching actual issuer material before signing is available."""
    configured_identity(monkeypatch)
    if selection == "missing_id":
        monkeypatch.delenv(ENV_KEYS[1])
    elif selection == "missing_key":
        monkeypatch.delenv(ENV_KEYS[2])
    elif selection == "unknown_id":
        monkeypatch.setenv(ENV_KEYS[1], "not-pinned")
    elif selection == "wrong_key":
        monkeypatch.setenv(ENV_KEYS[2], base64.b64encode(bytes(32)).decode())
    else:
        monkeypatch.setenv(ENV_KEYS[2], "invalid")
    with pytest.raises(ExperienceIdentityUnavailable) as failure:
        ExperienceIdentity.from_environment()
    assert str(failure.value) == "Experience signing or verifier configuration is unavailable"
