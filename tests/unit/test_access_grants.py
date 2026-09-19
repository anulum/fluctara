# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for operator access grants
"""Grant configuration, normalisation and expiry, driven through the public helpers."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from fluctara.billing.access_grants import (
    GRANTED_ACCESS_EMAILS_ENV,
    GRANTED_ACCESS_JSON_ENV,
    GRANTED_ACCESS_TIER_ENV,
    GrantedAccess,
    grant_from_record,
    grant_is_expired,
    load_configured_grants,
    normalise_email,
    split_email_list,
)


class TestNormaliseEmail:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("  Owner@Example.TEST ", "owner@example.test"),
            ("owner@example.test", "owner@example.test"),
            ("   ", None),
            ("", None),
        ],
    )
    def test_reduces_an_address_to_its_comparable_form(
        self, raw: str, expected: str | None
    ) -> None:
        assert normalise_email(raw) == expected

    @pytest.mark.parametrize("raw", [None, 42, True, {"email": "a@b.c"}, ["a@b.c"]])
    def test_a_non_string_is_not_an_address(self, raw: object) -> None:
        assert normalise_email(raw) is None


class TestSplitEmailList:
    def test_accepts_commas_semicolons_and_newlines_together(self) -> None:
        raw = "One@Example.test, two@example.test;three@example.test\nfour@example.test"
        assert split_email_list(raw) == [
            "one@example.test",
            "two@example.test",
            "three@example.test",
            "four@example.test",
        ]

    def test_drops_blank_entries_rather_than_creating_empty_grants(self) -> None:
        assert split_email_list("a@b.c,, ;\n,d@e.f") == ["a@b.c", "d@e.f"]

    def test_an_empty_allowlist_configures_nothing(self) -> None:
        assert split_email_list("") == []


class TestLoadConfiguredGrants:
    def test_an_empty_environment_configures_no_grants(self) -> None:
        assert load_configured_grants({}) == {}

    def test_the_allowlist_confers_the_default_tier(self) -> None:
        grants = load_configured_grants({GRANTED_ACCESS_EMAILS_ENV: "Owner@Example.test"})
        assert grants == {
            "owner@example.test": GrantedAccess(
                email="owner@example.test", tier="ENTERPRISE", reason="grandfathered"
            )
        }

    def test_the_default_tier_is_configurable(self) -> None:
        grants = load_configured_grants(
            {GRANTED_ACCESS_EMAILS_ENV: "a@b.c", GRANTED_ACCESS_TIER_ENV: "PRO"}
        )
        assert grants["a@b.c"].tier == "PRO"

    def test_json_objects_carry_tier_reason_and_expiry(self) -> None:
        raw = json.dumps(
            {
                "First@Example.test": {
                    "tier": "PREMIUM",
                    "reason": "early supporter",
                    "expires_at": "2030-01-01T00:00:00+00:00",
                },
                "second@example.test": "PRO",
            }
        )
        grants = load_configured_grants({GRANTED_ACCESS_JSON_ENV: raw})
        assert grants["first@example.test"] == GrantedAccess(
            email="first@example.test",
            tier="PREMIUM",
            reason="early supporter",
            expires_at="2030-01-01T00:00:00+00:00",
        )
        assert grants["second@example.test"].tier == "PRO"
        assert grants["second@example.test"].reason == "grandfathered"

    def test_a_json_list_accepts_bare_addresses_and_objects(self) -> None:
        raw = json.dumps(
            ["plain@example.test", {"email": "rich@example.test", "tier": "PREMIUM"}, 42]
        )
        grants = load_configured_grants({GRANTED_ACCESS_JSON_ENV: raw})
        assert grants["plain@example.test"].tier == "ENTERPRISE"
        assert grants["rich@example.test"].tier == "PREMIUM"
        assert len(grants) == 2

    @pytest.mark.parametrize("expiry", [12345, {"at": "now"}, ""])
    def test_a_present_invalid_expiry_cannot_create_a_lifetime_grant(self, expiry: object) -> None:
        raw = json.dumps({"a@b.c": {"tier": "PRO", "expires_at": expiry}})
        assert load_configured_grants({GRANTED_ACCESS_JSON_ENV: raw}) == {}
        assert (
            load_configured_grants(
                {GRANTED_ACCESS_EMAILS_ENV: "a@b.c", GRANTED_ACCESS_JSON_ENV: raw}
            )
            == {}
        )

    def test_explicit_null_expiry_remains_a_lifetime_grant(self) -> None:
        raw = json.dumps({"a@b.c": {"tier": "PRO", "expires_at": None}})
        assert load_configured_grants({GRANTED_ACCESS_JSON_ENV: raw})["a@b.c"].expires_at is None

    def test_an_entry_without_a_usable_address_is_dropped(self) -> None:
        raw = json.dumps([{"tier": "PRO"}, {"email": "  ", "tier": "PRO"}])
        assert load_configured_grants({GRANTED_ACCESS_JSON_ENV: raw}) == {}

    def test_a_value_that_is_neither_a_tier_nor_an_object_takes_the_default(self) -> None:
        """An unusable value must not drop a configured address, nor invent a tier."""
        raw = json.dumps({"a@b.c": 42, "d@e.f": None})
        grants = load_configured_grants({GRANTED_ACCESS_JSON_ENV: raw})
        assert grants["a@b.c"].tier == "ENTERPRISE"
        assert grants["d@e.f"].tier == "ENTERPRISE"
        assert grants["a@b.c"].reason == "grandfathered"

    def test_malformed_json_leaves_the_allowlist_standing(self) -> None:
        """Grants configured correctly must not be discarded by a broken sibling."""
        grants = load_configured_grants(
            {GRANTED_ACCESS_EMAILS_ENV: "a@b.c", GRANTED_ACCESS_JSON_ENV: "{not json"}
        )
        assert list(grants) == ["a@b.c"]

    def test_blank_json_is_not_an_error(self) -> None:
        grants = load_configured_grants(
            {GRANTED_ACCESS_EMAILS_ENV: "a@b.c", GRANTED_ACCESS_JSON_ENV: "   "}
        )
        assert list(grants) == ["a@b.c"]

    def test_json_that_is_neither_object_nor_list_configures_nothing_extra(self) -> None:
        grants = load_configured_grants(
            {GRANTED_ACCESS_EMAILS_ENV: "a@b.c", GRANTED_ACCESS_JSON_ENV: '"a string"'}
        )
        assert list(grants) == ["a@b.c"]

    def test_json_overrides_an_allowlist_entry_for_the_same_address(self) -> None:
        raw = json.dumps({"a@b.c": {"tier": "PREMIUM", "reason": "reviewed"}})
        grants = load_configured_grants(
            {GRANTED_ACCESS_EMAILS_ENV: "a@b.c", GRANTED_ACCESS_JSON_ENV: raw}
        )
        assert grants["a@b.c"].tier == "PREMIUM"
        assert grants["a@b.c"].reason == "reviewed"


class TestGrantFromRecord:
    def test_rebuilds_a_grant_from_its_persisted_row(self) -> None:
        record = {
            "email": "a@b.c",
            "tier": "PRO",
            "reason": "reviewed",
            "expires_at": "2030-01-01T00:00:00+00:00",
        }
        assert grant_from_record(record) == GrantedAccess(
            email="a@b.c",
            tier="PRO",
            reason="reviewed",
            expires_at="2030-01-01T00:00:00+00:00",
        )

    def test_a_null_expiry_reads_as_lifetime(self) -> None:
        record = {"email": "a@b.c", "tier": "PRO", "reason": "r", "expires_at": None}
        assert grant_from_record(record).expires_at is None

    @pytest.mark.parametrize("expires_at", [12345, {"at": "now"}, b"invalid"])
    def test_a_corrupt_expiry_cannot_read_as_lifetime(self, expires_at: object) -> None:
        record = {"email": "a@b.c", "tier": "PRO", "reason": "r", "expires_at": expires_at}
        with pytest.raises(ValueError, match="Grant expiry has an invalid type"):
            grant_from_record(record)


class TestGrantIsExpired:
    def test_a_grant_without_an_expiry_never_expires(self) -> None:
        assert grant_is_expired(None) is False
        assert grant_is_expired("") is True

    def test_a_future_expiry_is_still_valid(self) -> None:
        future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        assert grant_is_expired(future) is False

    def test_a_past_expiry_is_expired(self) -> None:
        past = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
        assert grant_is_expired(past) is True

    def test_a_zulu_suffix_is_understood(self) -> None:
        assert grant_is_expired("2000-01-01T00:00:00Z") is True

    def test_a_naive_timestamp_is_read_as_utc(self) -> None:
        assert grant_is_expired("2000-01-01T00:00:00") is True

    def test_an_unparseable_expiry_withholds_the_grant(self) -> None:
        """A grant whose validity cannot be established is withheld, not honoured."""
        assert grant_is_expired("whenever") is True
