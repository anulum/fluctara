# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Language publication and passage reviews
"""Exercise protected content in real page editions, player scripts and checkout forms."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from shutil import copy2, copytree

from bs4 import BeautifulSoup, Tag
from tools.public_locale_passages import PassagePolicy, passages, receipt
from tools.public_locale_site import (
    LANGUAGES,
    assemble,
    read_json,
    routes,
    slots,
    source_receipt,
)

ROOT = Path(__file__).resolve().parents[2]
OFFERS = ROOT / "operations/catalogue/build_offers.json"
OFFER = "programmes/instant-calm/index.html"
WARNING = "Your system asks for reduced motion, so the flashing views stay off."


def one(doc: Tag, selector: str) -> Tag:
    """Require one unambiguous DOM target in the real artifact."""
    (item,) = doc.select(selector)
    return item


def html(path: Path) -> BeautifulSoup:
    """Read the same Unicode text the browser receives."""
    return BeautifulSoup(path.read_text(), "html.parser")


class PassageReviewTest(unittest.TestCase):
    """Build private copies of the actual inputs without writing release approvals."""

    def setUp(self) -> None:
        """Use a small set of public pages and all of the actual edition scripts."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.site = root / "source"
        self.tables = root / "locales"
        self.out = root / "out"
        self.path = self.tables / "passages.json"
        origin = ROOT / "docs/site"
        copytree(origin / "js", self.site / "js")
        copytree(ROOT / "operations/locales", self.tables)
        for path in (
            "index.html",
            "safety/index.html",
            "statistics/index.html",
            "statutory-rights/index.html",
            OFFER,
        ):
            target = self.site / path
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(origin / path, target)
        entries = "".join(
            f"<url><loc>https://fluctara.com{route}</loc></url>" for route in routes(self.site)
        )
        (self.site / "sitemap.xml").write_text(
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'
        )
        self.sk = read_json(self.tables / "sk.json")
        self.consent = one(html(self.site / "index.html"), "label.preview-consent")
        self.text = self.consent.get_text(strip=True)
        self.policy = read_json(self.path)
        self.policy["approved"] = {}
        self.path.write_text(json.dumps(self.policy))

    def approve_editions(self, *editions: str) -> None:
        """Give the disposable edition its general receipt, independent of specific wording."""
        source = source_receipt(self.site, routes(self.site), OFFERS, self.tables / "runtime.json")
        approvals = {
            lang: {
                "source_sha256": source,
                "translation_sha256": hashlib.sha256(
                    (self.tables / f"{lang}.json").read_bytes()
                ).hexdigest(),
            }
            for lang in editions
        }
        (self.tables / "publication.json").write_text(json.dumps({"approved": approvals}))

    def test_edition_approval_cannot_translate_safety_or_consent(self) -> None:
        """Protect complete warnings, inline links, metadata and runtime messages."""
        self.approve_editions("sk")
        assemble(self.site, self.tables, OFFERS, self.out)
        edition = self.out / "sk"
        page = html(edition / OFFER)
        original = html(self.site / OFFER)
        labels = "form.purchase-form label:has(input[type=checkbox]), label.preview-consent"
        actual = page.select(labels)
        self.assertEqual(len(actual), 5)
        for source, target in zip(original.select(labels), actual, strict=True):
            self.assertEqual(target.get_text(), source.get_text())
            self.assertEqual(target["lang"], "en")
            self.assertEqual(target["translate"], "no")
        self.assertEqual(len(page.select('label[lang=en] a[href="/sk/statutory-rights/"]')), 2)
        self.assertEqual(len(page.select("form.purchase-form input[type=checkbox][required]")), 4)
        self.assertIn(self.sk["Purchase email"], page.get_text())
        self.assertIn("the English text takes precedence", one(page, "nav.language-editions").text)
        self.assertEqual(one(page, "#preview-stop")["lang"], "en")
        safety = html(edition / "safety/index.html")
        english = html(self.site / "safety/index.html")
        self.assertEqual(one(safety, "title")["lang"], "en")
        for selector in ("meta[name=description]", 'meta[property="og:description"]'):
            self.assertEqual(one(safety, selector)["lang"], "en")
            self.assertEqual(one(safety, selector)["content"], one(english, selector)["content"])
        summary = one(english, 'meta[property="og:description"]')["content"]
        for selector in ('meta[property="og:image:alt"]', 'meta[name="twitter:image:alt"]'):
            self.assertEqual(one(safety, selector)["lang"], "en")
            self.assertEqual(one(safety, selector)["translate"], "no")
            self.assertEqual(one(safety, selector)["content"], f"Listening safety. {summary}")
        limits = "main .topic-bullets li"
        self.assertEqual(len(safety.select(limits)), 7)
        for source, target in zip(english.select(limits), safety.select(limits), strict=True):
            self.assertEqual(target.get_text(), source.get_text())
            self.assertEqual(target["lang"], "en")
        player = (edition / "js/preview.js").read_text()
        self.assertIn(WARNING, player)
        self.assertNotIn(self.sk[WARNING], player)
        self.assertIn("Pulsing light ", player)
        one(page, "#preview-arm-warning[data-english-warning][data-english-reduced][lang=en]")
        one(page, "#preview-kind[data-english-entrainment]")

    def test_one_receipt_is_limited_to_its_language_and_actual_passage(self) -> None:
        """A specific receipt can release just one consent and one live player state."""
        preview = read_json(self.tables / "runtime.json")["preview.js"]
        expression = next(expr for expr, source in preview.items() if source == WARNING)
        receipts = dict(
            [
                receipt(str(self.consent), "sk", [self.sk[self.text]]),
                receipt(expression, "sk", [self.sk[WARNING]]),
            ]
        )
        self.policy["approved"] = {"sk": receipts, "de": receipts}
        self.path.write_text(json.dumps(self.policy))
        self.approve_editions("sk", "de")
        assemble(self.site, self.tables, OFFERS, self.out)
        page = html(self.out / "sk/index.html")
        self.assertEqual(
            one(page, "label.preview-consent").get_text(strip=True), self.sk[self.text]
        )
        one(page, "#preview-arm-warning[data-english-warning]:not([data-english-reduced])")
        player = (self.out / "sk/js/preview.js").read_text()
        self.assertIn(self.sk[WARNING], player)
        self.assertNotIn(WARNING, player)
        self.assertIn("Pulsing light ", player)
        other = html(self.out / "de/index.html")
        self.assertEqual(
            one(other, "label.preview-consent[lang=en]").get_text(strip=True), self.text
        )
        one(other, "#preview-arm-warning[data-english-warning][data-english-reduced]")
        self.assertIn(WARNING, (self.out / "de/js/preview.js").read_text())

        self.sk[self.text] += "!"
        self.sk[WARNING] += "!"
        (self.tables / "sk.json").write_text(json.dumps(self.sk))
        self.approve_editions("sk")
        changed = self.out.with_name("changed")
        assemble(self.site, self.tables, OFFERS, changed)
        page = html(changed / "sk/index.html")
        self.assertEqual(
            one(page, "label.preview-consent[lang=en]").get_text(strip=True), self.text
        )
        self.assertIn(WARNING, (changed / "sk/js/preview.js").read_text())

    def test_a_changed_control_must_be_reviewed_again(self) -> None:
        """The same words next to a different checkbox do not carry over a receipt."""
        self.policy["approved"] = {
            "sk": dict([receipt(str(self.consent), "sk", [self.sk[self.text]])])
        }
        self.path.write_text(json.dumps(self.policy))
        page = self.site / "index.html"
        page.write_text(
            page.read_text().replace('id="preview-consent"', 'id="preview-consent" required')
        )
        self.approve_editions("sk")
        assemble(self.site, self.tables, OFFERS, self.out)
        actual = one(html(self.out / "sk/index.html"), "label.preview-consent[lang=en]")
        self.assertEqual(actual.get_text(strip=True), self.text)
        one(actual, "input[required]")

    def test_invalid_slots_cannot_separate_consent_from_its_control(self) -> None:
        """Reject removed text and attempts to attach an attribute to a text node."""
        policy = PassagePolicy.read(self.policy)
        source = html(self.site / "index.html")
        node, _, text = next(item for item in slots(source) if item[2].strip() == self.text)
        with self.assertRaisesRegex(ValueError, "Missing element for translated attribute"):
            policy.translate("/", "sk", [(node, "title", "Preview")], str.upper)
        self.assertEqual(node.find_parent("label"), self.consent)
        node.extract()
        with self.assertRaisesRegex(ValueError, "Detached language slot"):
            list(passages([(node, None, text)]))

    def test_changed_sources_and_reclassification_require_inventory_review(self) -> None:
        """Even new language receipts cannot silently drop a classified warning."""
        page = self.site / "index.html"
        original = page.read_text()
        page.write_text(original.replace(self.text, self.text + "!"))
        self.sk[self.text + "!"] = self.sk[self.text] + "!"
        (self.tables / "sk.json").write_text(json.dumps(self.sk))
        self.approve_editions("sk")
        with self.assertRaisesRegex(ValueError, "Review English passages"):
            assemble(self.site, self.tables, OFFERS, self.out)
        self.assertFalse(self.out.exists())

        page.write_text(original)
        self.policy["html"].remove(self.text)
        self.path.write_text(json.dumps(self.policy))
        self.approve_editions("sk")
        with self.assertRaisesRegex(ValueError, "Review English passages"):
            assemble(self.site, self.tables, OFFERS, self.out)
        self.assertFalse(self.out.exists())

    def test_runtime_reviews_are_part_of_the_edition_receipt(self) -> None:
        """An independent decision invalidates the old release and cannot lose a state."""
        self.approve_editions("sk")
        del self.policy["preview"]["warning"]
        self.path.write_text(json.dumps(self.policy))
        with self.assertRaisesRegex(ValueError, "three separate preview messages"):
            assemble(self.site, self.tables, OFFERS, self.out)
        self.policy["preview"]["warning"] = "Preview"
        self.path.write_text(json.dumps(self.policy))
        with self.assertRaisesRegex(ValueError, "receipt is stale"):
            assemble(self.site, self.tables, OFFERS, self.out)
        self.approve_editions("sk")
        with self.assertRaisesRegex(ValueError, "Review English passages for runtime.json"):
            assemble(self.site, self.tables, OFFERS, self.out)
        self.policy["html"].append(self.text)
        self.path.write_text(json.dumps(self.policy))
        with self.assertRaisesRegex(ValueError, "duplicate protected passage"):
            assemble(self.site, self.tables, OFFERS, self.out)
        self.assertFalse(self.out.exists())

    def test_a_new_script_message_also_needs_classification(self) -> None:
        """Adding another player or moving a warning cannot bypass the inventory."""
        path = self.tables / "runtime.json"
        runtime = read_json(path)
        runtime["main.js"]["'Additional warning'"] = "Additional warning"
        path.write_text(json.dumps(runtime))
        self.approve_editions("sk")
        with self.assertRaisesRegex(ValueError, "Review English passages for runtime.json"):
            assemble(self.site, self.tables, OFFERS, self.out)
        self.assertFalse(self.out.exists())

    def test_private_statistics_never_start_the_live_reader(self) -> None:
        """Drop the reader in every preview, including English, and block connections."""
        assemble(self.site, self.tables, OFFERS, self.out, draft=True)
        for code in ("", *LANGUAGES):
            with self.subTest(code=code):
                page = html(self.out / code / "statistics/index.html")
                self.assertFalse(page.select('script[src$="statistics.js"]'))
                policy = one(page, 'meta[http-equiv="Content-Security-Policy"]')["content"]
                self.assertIn("connect-src 'none'", policy)
                self.assertNotIn("connect-src https:", policy)
                self.assertEqual(
                    one(page, "#public-statistics-card")["data-statistics-state"], "unavailable"
                )
