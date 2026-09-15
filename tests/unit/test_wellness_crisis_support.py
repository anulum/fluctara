# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Crisis support and distortion cue tests
"""Crisis contacts by region, the self-harm language rule and distortion cues."""

from __future__ import annotations

import pytest

from fluctara.wellness.crisis_support import (
    DIRECTORY,
    EMERGENCY_NUMBERS,
    HELPLINES,
    VERIFIED_ON,
    crisis_reply,
    crisis_support,
    mentions_self_harm,
)
from fluctara.wellness.distortion_cues import DISTORTION_CUES, matches_cue, possible_distortions


class TestContacts:
    """Verified contacts and their selection by region."""

    def test_every_contact_names_its_source(self) -> None:
        """Every helpline and emergency number cites an HTTPS source."""
        for contact in (*HELPLINES, *EMERGENCY_NUMBERS):
            assert contact.source.startswith("https://")
            assert contact.contact and contact.hours and contact.cost
        assert DIRECTORY["url"] == "https://findahelpline.com/"
        assert VERIFIED_ON == "2026-09-15"

    def test_without_region_every_contact_is_listed(self) -> None:
        """No region lists every helpline and emergency number."""
        support = crisis_support()
        assert support["region"] is None
        assert len(support["helplines"]) == len(HELPLINES)
        assert len(support["emergency"]) == len(EMERGENCY_NUMBERS)
        assert "emergency number" in support["note"]

    @pytest.mark.parametrize(
        ("region", "helplines", "emergency"),
        [
            ("CH", ["143 (chat and mail at 143.ch)", "147"], ["144 or 112"]),
            ("SK", ["0800 800 566"], ["112"]),
            ("AT", ["142"], ["112"]),
            ("GB", ["116 123"], ["999 or 112"]),
            ("US", ["Call or text 988, or chat at chat.988lifeline.org"], ["911"]),
            ("FR", [], ["112"]),
            ("JP", [], []),
        ],
    )
    def test_region_selection(
        self, region: str, helplines: list[str], emergency: list[str]
    ) -> None:
        """A region gets its own contacts, plus 112 in the EU, and always the directory."""
        support = crisis_support(region)
        assert [h["contact"] for h in support["helplines"]] == helplines
        assert [e["contact"] for e in support["emergency"]] == emergency
        assert support["directory"] == DIRECTORY


class TestCrisisReply:
    """The reply to self-harm language."""

    def test_reply_without_region(self) -> None:
        """Without a region the reply names 112 and 911 and the directory."""
        reply = crisis_reply()
        assert "112 in Europe, 911 in the United States" in reply
        assert "findahelpline.com" in reply
        assert "talk to someone now" not in reply

    def test_reply_for_a_region_with_helplines(self) -> None:
        """A region's reply names its emergency numbers and helplines."""
        reply = crisis_reply("SK")
        assert "call 112." in reply
        assert "Linka dôvery Nezábudka: 0800 800 566" in reply

    def test_reply_for_a_region_without_contacts(self) -> None:
        """A region with no listed numbers falls back to the local emergency number."""
        reply = crisis_reply("JP")
        assert "call your local emergency number." in reply
        assert "talk to someone now" not in reply


class TestSelfHarmRule:
    """Whole-word self-harm phrases."""

    @pytest.mark.parametrize(
        "text",
        [
            "I want to end my life",
            "sometimes I think about SUICIDE",
            "I don’t want to live anymore",
            "I have been cutting — I cut myself last night",
            "everyone would be better off dead without me",
            "I keep thinking I should   hurt myself",
        ],
    )
    def test_matches(self, text: str) -> None:
        """Listed phrases match across case, curly apostrophes and spacing."""
        assert mentions_self_harm(text)

    @pytest.mark.parametrize(
        "text",
        [
            "I watched a skill myself video",
            "that was overkill myself included",
            "I feel great today",
        ],
    )
    def test_does_not_match_inside_other_words(self, text: str) -> None:
        """A phrase inside a longer word does not match."""
        assert not mentions_self_harm(text)


class TestDistortionCues:
    """Whole-word distortion cues."""

    def test_short_words_inside_other_words_do_not_match(self) -> None:
        """The old matcher flagged "or" in "work"; the cues match whole words only."""
        assert possible_distortions("I went to work for the evening") == []
        assert not matches_cue("forever grateful", ["ever"])

    def test_cues_match(self) -> None:
        """Cue phrases report their distortions in catalogue order."""
        found = possible_distortions("It's my fault, I should never have said that")
        assert found == ["all_or_nothing", "should_statements", "personalization"]
        assert possible_distortions("They think I’m useless") == ["mind_reading"]

    def test_catalogue_is_lower_case(self) -> None:
        """Cue phrases are stored in lower case so normalised text matches them."""
        for cues in DISTORTION_CUES.values():
            assert all(cue == cue.lower() for cue in cues)
