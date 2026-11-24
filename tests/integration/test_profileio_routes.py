# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profile Export/Import Route Contract Tests
"""Route contract of the profile export/import surface, singular and plural.

Real end-to-end tests against ``create_app()`` on an isolated database and rights store,
with consents granted and withdrawn through ``/api/v1/privacy`` (no mocks). Every test runs
on both ``/api/v1/profile`` and the plural alias ``/api/v1/profiles``:

* ``POST /export`` exports a client-supplied document and stores nothing;
* ``POST /import`` merges into the caller's stored profile (an empty one included), stores
  it and answers with the stored profile; it needs ``PUR-PERSONALISE``, and a
  ``biometric_baseline`` section also needs ``PUR-BIOMETRIC``;
* ``GET /export`` exports the stored profile; ``DELETE`` removes it, with no choice needed;
* ``PUR-BIOMETRIC`` withdrawal drops the stored ``biometric_baseline`` section, and erasure
  through the rights adapter removes the whole profile.

The pure parsing and merging are covered in ``tests/unit/test_profile_io.py``.
"""

from __future__ import annotations

import base64
import gzip
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.platform.profile_io import SECTIONS, ExportFormat, export_profile
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app
from tests.json_depth_support import DECODED_DEPTHS, REFUSED_DEPTHS, assert_parse_refusal

_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    """Serve each request a session on the isolated in-memory database."""
    with _Session() as db:
        yield db


_app = create_app()
_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Give every test an empty database and its own rights store."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "profile-io-route-key")
    reset_rights_store()
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield
    reset_rights_store()


@pytest.fixture(params=["/api/v1/profile", "/api/v1/profiles"])
def base(request: pytest.FixtureRequest) -> str:
    """Run the test on the singular path and on the plural alias."""
    return str(request.param)


def _as(user_id: str, *purposes: str) -> TestClient:
    """A client signed in as ``user_id`` that has granted ``purposes``."""
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    for purpose in purposes:
        granted = client.post("/api/v1/privacy/consent", json={"purpose": purpose, "granted": True})
        assert granted.status_code == 200, granted.text
    return client


def _import(client: TestClient, base: str, document: dict[str, Any], **extra: Any) -> Any:
    """POST ``document`` (JSON-encoded) to the import route with ``extra`` fields."""
    return client.post(f"{base}/import", json={"data": json.dumps(document), **extra})


def _stored(client: TestClient, base: str) -> dict[str, Any]:
    """The caller's stored profile, read back through ``GET /export``."""
    exported = client.get(f"{base}/export")
    assert exported.status_code == 200
    body = exported.json()
    assert body["format"] == "json"
    stored: dict[str, Any] = json.loads(body["data"])
    assert sorted(body["sections"]) == sorted(stored)
    return stored


class TestExportOfADocument:
    """``POST /export`` exports what the client sends and stores nothing."""

    def test_json_export_returns_the_real_envelope(self, base: str) -> None:
        """The JSON envelope carries the document, its sections and the helper's checksum."""
        profile = {"identity": {"name": "Ada"}, "preferences": {"theme": "dark"}}
        body = _as("ada").post(f"{base}/export", json={"profile_data": profile}).json()
        assert body["format"] == "json"
        assert body["sections"] == ["identity", "preferences"]
        assert json.loads(body["data"]) == profile
        assert body["checksum"] == export_profile(profile, ExportFormat.JSON).checksum

    def test_portable_export_round_trips_and_stores_nothing(self, base: str) -> None:
        """A portable export decodes back to the input and leaves the stored profile empty."""
        ada = _as("ada")
        profile = {"goals": {"target_hrv": 60}}
        body = ada.post(
            f"{base}/export", json={"profile_data": profile, "format": "portable"}
        ).json()
        raw = gzip.decompress(base64.urlsafe_b64decode(body["data"])).decode()
        assert json.loads(raw) == profile
        assert _stored(ada, base) == {}

    def test_a_deep_or_non_finite_document_is_422(self, base: str) -> None:
        """A decoded document nested too deep (33 up to 5000 levels) or holding NaN is a fixed 422.

        A body the interpreter's ``json`` decoder refuses (5000 levels on CPython 3.11,
        20000 on every interpreter) gets the body parser's fixed 400 instead, never a 500.
        """
        ada = _as("ada")
        deep: object = 1
        for _ in range(33):
            deep = {"a": deep}
        refused = ada.post(f"{base}/export", json={"profile_data": deep})
        assert refused.status_code == 422
        assert refused.json() == {"detail": "profile_data nested deeper than 32 levels"}
        for depth in DECODED_DEPTHS:
            very_deep = '{"profile_data": ' + '{"a": ' * depth + "1" + "}" * depth + "}"
            answered = ada.post(
                f"{base}/export", content=very_deep, headers={"Content-Type": "application/json"}
            )
            assert answered.status_code == 422
            assert answered.json() == {"detail": "profile_data nested deeper than 32 levels"}
        for depth in REFUSED_DEPTHS:
            too_deep = '{"profile_data": ' + '{"a": ' * depth + "1" + "}" * depth + "}"
            assert_parse_refusal(
                ada.post(
                    f"{base}/export", content=too_deep, headers={"Content-Type": "application/json"}
                )
            )
        nan = ada.post(
            f"{base}/export",
            content='{"profile_data": {"goals": NaN}}',
            headers={"Content-Type": "application/json"},
        )
        assert nan.status_code == 422
        assert nan.json() == {"detail": "profile_data holds a non-finite number"}

    def test_an_unknown_format_is_422_not_500(self, base: str) -> None:
        """An unknown export format is a 422, no longer a 500."""
        r = _as("ada").post(f"{base}/export", json={"profile_data": {}, "format": "xml"})
        assert r.status_code == 422


class TestImportStoresAndReturns:
    """An import merges into the stored profile, stores it and returns it."""

    def test_merge_into_an_empty_profile_stores_the_sections(self, base: str) -> None:
        """Merging into an empty profile stores the sections and returns them."""
        ada = _as("ada", "PUR-PERSONALISE")
        assert _stored(ada, base) == {}
        r = _import(ada, base, {"preferences": {"theme": "light"}, "goals": ["sleep"]})
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body["mode"] == "merge"
        assert body["sections_imported"] == ["preferences", "goals"]
        assert body["warnings"] == []
        assert body["profile"] == {"preferences": {"theme": "light"}, "goals": ["sleep"]}
        assert _stored(ada, base) == body["profile"]

    def test_merge_updates_dict_sections_key_by_key(self, base: str) -> None:
        """A second merge updates dictionary sections key by key and sets the others."""
        ada = _as("ada", "PUR-PERSONALISE")
        _import(ada, base, {"preferences": {"theme": "dark", "font": "serif"}, "goals": ["a"]})
        body = _import(ada, base, {"preferences": {"theme": "light"}, "goals": ["b"]}).json()
        assert body["profile"] == {
            "preferences": {"theme": "light", "font": "serif"},
            "goals": ["b"],
        }

    @pytest.mark.parametrize("imported", ["dark", [1, 2], None, 7])
    def test_a_non_dict_value_over_a_dict_section_replaces_it(
        self, base: str, imported: Any
    ) -> None:
        """A non-dictionary value imported over a dictionary section replaces it."""
        ada = _as("ada", "PUR-PERSONALISE")
        _import(ada, base, {"preferences": {"theme": "dark"}})
        r = _import(ada, base, {"preferences": imported})
        assert r.status_code == 200
        assert r.json()["profile"] == {"preferences": imported}

    def test_replace_keeps_only_the_document_and_warns_on_unknown_sections(self, base: str) -> None:
        """Replace keeps only the document's sections and warns about unknown ones."""
        ada = _as("ada", "PUR-PERSONALISE")
        _import(ada, base, {"preferences": {"theme": "dark"}, "goals": ["a"]})
        body = _import(
            ada, base, {"identity": {"name": "Bo"}, "not_a_section": 1}, mode="replace"
        ).json()
        assert body["success"] is True
        assert body["mode"] == "replace"
        assert body["sections_imported"] == ["identity"]
        assert body["warnings"] == ["Ignored unknown sections: not_a_section"]
        assert body["profile"] == {"identity": {"name": "Bo"}}
        assert _stored(ada, base) == {"identity": {"name": "Bo"}}

    def test_a_portable_document_is_imported(self, base: str) -> None:
        """A portable (gzip + base64) document is imported like a plain one."""
        ada = _as("ada", "PUR-PERSONALISE")
        portable = base64.urlsafe_b64encode(gzip.compress(b'{"goals": ["calm"]}')).decode()
        body = ada.post(f"{base}/import", json={"data": portable, "format": "portable"}).json()
        assert body["profile"] == {"goals": ["calm"]}

    def test_the_plural_and_singular_paths_share_one_stored_profile(self) -> None:
        """Both paths read and write the same stored profile."""
        ada = _as("ada", "PUR-PERSONALISE")
        _import(ada, "/api/v1/profile", {"goals": ["calm"]})
        assert _stored(ada, "/api/v1/profiles") == {"goals": ["calm"]}


class TestUnreadableDocumentsStoreNothing:
    """A document that cannot be read stores nothing and keeps the profile."""

    @pytest.mark.parametrize(
        ("data", "fmt", "reason"),
        [
            pytest.param("{not valid json", "json", "Parse error:", id="not-json"),
            pytest.param("[1, 2]", "json", "Invalid profile structure", id="not-an-object"),
            pytest.param(
                '{"goals": NaN}',
                "json",
                "Parse error: non-finite number NaN is not allowed",
                id="nan",
            ),
            pytest.param(
                '{"goals": -Infinity}',
                "json",
                "Parse error: non-finite number -Infinity",
                id="minus-infinity",
            ),
            pytest.param(
                '{"goals": 1e999}', "json", "Parse error: number 1e999 is out of range", id="1e999"
            ),
            pytest.param(
                base64.urlsafe_b64encode(
                    gzip.compress(b'{"preferences": {"pad": "' + b"x" * (8 * 1_048_576) + b'"}}')
                ).decode(),
                "portable",
                "Parse error: portable profile is larger than 1048576 bytes once decompressed",
                id="portable-bomb",
            ),
        ],
    )
    def test_refused_with_the_reason_and_the_unchanged_profile(
        self, base: str, data: str, fmt: str, reason: str
    ) -> None:
        """The answer names the reason and returns the unchanged stored profile."""
        ada = _as("ada", "PUR-PERSONALISE")
        _import(ada, base, {"goals": ["kept"]})
        r = ada.post(f"{base}/import", json={"data": data, "format": fmt})
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is False
        assert body["sections_imported"] == []
        assert body["warnings"][0].startswith(reason)
        assert body["profile"] == {"goals": ["kept"]}
        assert _stored(ada, base) == {"goals": ["kept"]}

    def test_a_deep_document_is_refused_and_the_next_import_works(self, base: str) -> None:
        """A 400-level document is refused (not a 500), and a valid import still succeeds."""
        ada = _as("ada", "PUR-PERSONALISE")
        _import(ada, base, {"goals": ["kept"]})
        deep = '{"preferences": ' + '{"a": ' * 400 + "1" + "}" * 400 + "}"
        r = ada.post(f"{base}/import", json={"data": deep})
        assert r.status_code == 200
        assert r.json()["success"] is False
        assert r.json()["warnings"] == ["Parse error: profile nested deeper than 32 levels"]
        assert _stored(ada, base) == {"goals": ["kept"]}
        after = _import(ada, base, {"goals": ["ok"]})
        assert after.status_code == 200
        assert after.json()["profile"] == {"goals": ["ok"]}

    def test_a_merge_of_only_unknown_sections_writes_nothing(self, base: str) -> None:
        """A merge with no known section changes nothing and stores no row."""
        ada = _as("ada", "PUR-PERSONALISE")
        body = _import(ada, base, {"bogus": 1}).json()
        assert body["success"] is True
        assert body["sections_imported"] == []
        assert body["profile"] == {}
        assert ada.delete(base).json() == {"deleted": False}

    def test_an_oversized_plain_document_stops_at_the_body_limit(self, base: str) -> None:
        """A plain document over 1 MiB is stopped by the request-body limit (413)."""
        ada = _as("ada", "PUR-PERSONALISE")
        _import(ada, base, {"goals": ["kept"]})
        r = _import(ada, base, {"goals": "x" * 1_048_576})
        assert r.status_code == 413
        assert _stored(ada, base) == {"goals": ["kept"]}

    @pytest.mark.parametrize(
        "extra",
        [
            {"existing": {"preferences": {"contrast": "high"}}},
            {"format": "xml"},
            {"mode": "append"},
        ],
    )
    def test_a_client_profile_or_an_unknown_mode_is_422(
        self, base: str, extra: dict[str, Any]
    ) -> None:
        """A client-supplied profile, an unknown format or an unknown mode is 422."""
        ada = _as("ada", "PUR-PERSONALISE")
        assert _import(ada, base, {"goals": ["x"]}, **extra).status_code == 422
        assert _stored(ada, base) == {}


class TestChoices:
    """The import needs the personalisation choice, a baseline also the biometric one."""

    def test_without_the_personalisation_choice_nothing_is_stored(self, base: str) -> None:
        """Without ``PUR-PERSONALISE`` the import is refused and nothing is stored."""
        ada = _as("ada")
        r = _import(ada, base, {"goals": ["x"]})
        assert r.status_code == 403
        assert _stored(ada, base) == {}

    def test_a_baseline_section_needs_the_biometric_choice(self, base: str) -> None:
        """A ``biometric_baseline`` section without ``PUR-BIOMETRIC`` is refused whole."""
        ada = _as("ada", "PUR-PERSONALISE")
        r = _import(ada, base, {"goals": ["x"], "biometric_baseline": {"hrv_rmssd": 42}})
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "privacy_choice_required"
        assert _stored(ada, base) == {}

    def test_withdrawing_the_biometric_choice_drops_the_stored_baseline(self, base: str) -> None:
        """Withdrawing ``PUR-BIOMETRIC`` drops the stored baseline and keeps the rest."""
        ada = _as("ada", "PUR-PERSONALISE", "PUR-BIOMETRIC")
        body = _import(ada, base, {"goals": ["x"], "biometric_baseline": {"hrv_rmssd": 42}}).json()
        assert body["profile"]["biometric_baseline"] == {"hrv_rmssd": 42}
        withdrawn = ada.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert withdrawn.json() == {"withdrawn": True}
        assert _stored(ada, base) == {"goals": ["x"]}

    def test_export_and_delete_need_no_choice(self, base: str) -> None:
        """After withdrawing ``PUR-PERSONALISE`` the caller can still export and delete."""
        ada = _as("ada", "PUR-PERSONALISE")
        _import(ada, base, {"goals": ["x"]})
        assert ada.post("/api/v1/privacy/consent/withdraw/PUR-PERSONALISE").status_code == 200
        assert _stored(ada, base) == {"goals": ["x"]}
        deleted = ada.delete(base)
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": True}
        assert _stored(ada, base) == {}
        assert ada.delete(base).json() == {"deleted": False}


class TestOwnership:
    """A stored profile belongs to its account and leaves with it."""

    def test_an_account_never_sees_or_deletes_another_profile(self, base: str) -> None:
        """Another account neither sees nor deletes the profile, and keeps its own."""
        ada = _as("ada", "PUR-PERSONALISE")
        bob = _as("bob", "PUR-PERSONALISE")
        _import(ada, base, {"goals": ["ada"]})
        assert _stored(bob, base) == {}
        assert bob.delete(base).json() == {"deleted": False}
        assert _import(bob, base, {"goals": ["bob"]}).json()["profile"] == {"goals": ["bob"]}
        assert _stored(ada, base) == {"goals": ["ada"]}

    def test_erasure_through_the_rights_adapter_removes_the_profile(self, base: str) -> None:
        """Access exports the profile row and erasure removes it."""
        ada = _as("ada-erase", "PUR-PERSONALISE")
        _import(ada, base, {"goals": ["x"]})
        with _Session() as db:
            exported = GenericStoreRightsAdapter(db).process(
                RightsOperation.ACCESS, "ada-erase", "job-access"
            )
            assert "profile_io" in str(exported.artifact)
            GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, "ada-erase", "job-erase")
        assert _stored(ada, base) == {}


class TestCatalogueAndAuth:
    """The section catalogue and the authentication contract."""

    def test_lists_the_shared_section_catalogue(self, base: str) -> None:
        """Both paths list the shared section catalogue."""
        assert _as("ada").get(f"{base}/sections").json() == {"sections": SECTIONS}

    def test_every_route_requires_authentication(self, base: str) -> None:
        """Every route answers 401 without a token."""
        anon = TestClient(_app)
        assert anon.get(f"{base}/sections").status_code == 401
        assert anon.get(f"{base}/export").status_code == 401
        assert anon.post(f"{base}/export", json={"profile_data": {}}).status_code == 401
        assert anon.post(f"{base}/import", json={"data": "{}"}).status_code == 401
        assert anon.delete(base).status_code == 401
