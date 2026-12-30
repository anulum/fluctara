# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public language edition publication tests
"""Exercise the artifact builder with an actual English page and real translations."""

import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from shutil import copy2, copytree

from bs4 import BeautifulSoup, Tag
from tools.public_locale_site import (
    LANGUAGES,
    PAGE_FORMAT,
    SOURCE_LANGUAGE_NOTE,
    assemble,
    numbers,
    protected,
    read_json,
    routes,
    source_receipt,
    strings,
    translated,
    verify_artifact,
)
from tools.public_share_cards import CJK_CLOSE, CJK_OPEN, card_font, wrap_cjk

ROOT = Path(__file__).resolve().parents[2]


def one(doc: BeautifulSoup | Tag, selector: str) -> Tag:
    """Return the element a selector must find, failing the test when it is absent."""
    found = doc.select_one(selector)
    if found is None:
        raise AssertionError(f"missing element: {selector}")
    return found


class LanguagePublicationTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.site = root / "source"
        self.site.mkdir()
        (self.site / "sitemap.xml").write_text(
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://fluctara.com/</loc></url></urlset>"
        )
        origin = ROOT / "docs/site"
        copy2(origin / "index.html", self.site)
        copytree(origin / "js", self.site / "js")
        self.tables = root / "locales"
        copytree(ROOT / "operations/locales", self.tables)
        self.offers = ROOT / "operations/catalogue/build_offers.json"
        self.out = root / "artifact"

    def approve(self, *languages: str) -> None:
        receipt = source_receipt(
            self.site, routes(self.site), self.offers, self.tables / "runtime.json"
        )
        approvals = {}
        for code in languages:
            digest = hashlib.sha256((self.tables / f"{code}.json").read_bytes()).hexdigest()
            approvals[code] = {"source_sha256": receipt, "translation_sha256": digest}
        (self.tables / "publication.json").write_text(json.dumps({"approved": approvals}))

    def test_draft_tables_are_free_of_translation_memory_artifacts(self) -> None:
        """Validate stored strings even when their edition has no publication receipt."""
        terms = protected(self.offers)
        residue = re.compile(
            r"\. ?kgm\b|[a-z]City (?:name \(|in )|语Name|⁇|\ufffd"
            r"|([\u4e00-\u9fff])\1{5,}"
        )
        identifiers = re.compile(
            r"\bfluctara\.(?:devices|evidence)\.[\w-]+|\b(?:app\.)?fluctara\.com\b"
            r"|\b[a-z]+(?:_[a-z]+)+\b|/statistics/|GET /api/v1/public/statistics"
            r"|\b(?:connect-src|no-referrer|0x[0-9A-Fa-f]{4})\b"
        )
        status_symbols = re.compile("[◆●◈○✓]")
        for code in LANGUAGES:
            table = read_json(self.tables / f"{code}.json")
            with self.subTest(language=code):
                for source, target in table.items():
                    self.assertNotRegex(target, residue, msg=source)
                    rendered = translated(source, table, terms)
                    self.assertEqual(
                        status_symbols.findall(target), status_symbols.findall(source), msg=source
                    )
                    for name in identifiers.findall(source):
                        self.assertIn(name, rendered, msg=source)

    def test_draft_device_names_and_terminal_commands_remain_usable(self) -> None:
        """Keep model labels identifiable and the developer page commands copyable."""
        terms = protected(self.offers)
        page = (ROOT / "docs/site/developers/index.html").read_text()
        labels = BeautifulSoup(page, "html.parser").select("dt")
        commands = [tag.get_text() for tag in labels if tag.get_text().startswith("fluctara ")]
        self.assertIn("fluctara serve", commands)
        for code in LANGUAGES:
            table = read_json(self.tables / f"{code}.json")
            for label in [*commands, "Garmin", "Spire", "Mendi fNIRS", "Faraday"]:
                with self.subTest(language=code, label=label):
                    rendered = translated(label, table, terms)
                    if " and " in label:
                        for command in label.split(" and "):
                            self.assertIn(command, rendered)
                    else:
                        self.assertEqual(rendered, label)

    def test_sensory_edition_loads_its_counters_and_the_shared_relief(self) -> None:
        """Keep the real atlas script list, including the shared untranslated data scripts."""
        origin = ROOT / "docs/site"
        source = BeautifulSoup((origin / "sensory/index.html").read_text(), "html.parser")
        (self.site / "assets").mkdir()
        copy2(origin / "assets/sensory-relief.svg", self.site / "assets")
        page = self.add_page("/sensory/", self.site / "index.html")
        doc = BeautifulSoup(page.read_text(), "html.parser")
        one(doc, 'link[rel="canonical"]')["href"] = "https://fluctara.com/sensory/"
        # Isolate the atlas script declarations from separately reviewed catalogue prose.
        for script in source.select('script[src*="/sensory-"]'):
            one(doc, "head").append(script)
        page.write_text(doc.decode(formatter=PAGE_FORMAT))
        assemble(self.site, self.tables, self.offers, self.out, draft=True)
        for code in LANGUAGES:
            with self.subTest(language=code):
                path = self.out / code / "sensory/index.html"
                edition = BeautifulSoup(path.read_text(), "html.parser")
                one(edition, 'script[src="/js/sensory-data.js"]')
                for name in ("map", "guide", "ecosystem", "anatomy"):
                    url = f"/{code}/js/sensory-{name}.js"
                    one(edition, f'script[src="{url}"]')
                    script_text = (self.out / url.lstrip("/")).read_text()
                    self.assertNotIn("'Showing ' +", script_text)
                    self.assertNotIn(" remaining)'", script_text)
                anatomy = (self.out / code / "js/sensory-anatomy.js").read_text()
                self.assertNotIn("../assets/sensory-relief.svg", anatomy)
                self.assertIn("/assets/sensory-relief.svg#posterior", anatomy)
                self.assertIn("/assets/sensory-relief.svg", anatomy)
        relief = Path("assets/sensory-relief.svg")
        self.assertEqual((self.out / relief).read_bytes(), (origin / relief).read_bytes())
        for name in ("map", "guide", "ecosystem", "anatomy"):
            path = Path(f"js/sensory-{name}.js")
            self.assertEqual((self.out / path).read_bytes(), (origin / path).read_bytes())

    def test_runtime_counters_preserve_their_own_operands_in_translation_order(self) -> None:
        """Check independent numeric expressions and literal quotes in a compiled edition."""
        path = self.tables / "sk.json"
        table = read_json(path)
        table["Showing {visible} of {total} interfaces"] = (
            "Z celkového počtu {total} sa zobrazuje {visible} · 'Play'"
        )
        path.write_text(json.dumps(table))
        self.approve("sk")
        assemble(self.site, self.tables, self.offers, self.out)
        scripts = self.out / "sk/js"
        self.assertTrue((scripts / "sensory-map.js").is_file())
        sensory = (scripts / "sensory-map.js").read_text()
        self.assertIn("Z celkového počtu", sensory)
        self.assertIn("· 'Play'", sensory)
        self.assertIn('.replace("{visible}", shown)', sensory)
        self.assertIn('.replace("{total}", snapshot.interfaces.length)', sensory)
        guide = (scripts / "sensory-guide.js").read_text()
        self.assertIn('.replace("{visible}", Math.min(filtered.length, state.limit))', guide)
        self.assertIn('.replace("{total}", filtered.length)', guide)
        self.assertIn('.replace("{remaining}", remaining)', guide)
        ecosystem = (scripts / "sensory-ecosystem.js").read_text()
        self.assertIn('.replace("{visible}", visible.length)', ecosystem)
        self.assertIn('.replace("{all}", counts.total_manufacturers)', ecosystem)
        main = (scripts / "main.js").read_text()
        self.assertIn('.replace("{total}", evidenceCards.length)', main)
        self.assertIn('.replace("{visible}", visible)', main)

    def test_invalid_runtime_counters_stop_the_build_before_publication(self) -> None:
        """Reject missing, duplicate and unbound counter fields even with a fresh receipt."""
        path = self.tables / "sk.json"
        table = read_json(path)
        for target, error in (
            ("{visible}", "Lost identifier"),
            ("{visible} {total} {visible}", "placeholder"),
            ("{visible} {total} {other}", "placeholder"),
        ):
            with self.subTest(target=target):
                destination = self.out / error / str(len(target))
                table["Showing {visible} of {total} interfaces"] = target
                path.write_text(json.dumps(table))
                self.approve("sk")
                with self.assertRaisesRegex(ValueError, error):
                    assemble(self.site, self.tables, self.offers, destination)
                self.assertFalse(destination.exists())

    def test_changed_atlas_script_stops_the_build(self) -> None:
        """The manifest may only rewrite expressions present in the reviewed scripts."""
        path = self.site / "js/sensory-anatomy.js"
        path.write_text(path.read_text().replace("sensory-relief.svg#posterior", "back.svg"))
        self.approve("sk")
        with self.assertRaisesRegex(ValueError, "Runtime source changed.*sensory-anatomy"):
            assemble(self.site, self.tables, self.offers, self.out)
        self.assertFalse(self.out.exists())

    def test_only_reviewed_edition_appears_in_artifact(self) -> None:
        self.approve("de")
        assemble(self.site, self.tables, self.offers, self.out)
        self.assertFalse((self.out / "sk").exists())
        doc = BeautifulSoup((self.out / "de/index.html").read_text(), "html.parser")
        graph = json.loads(one(doc, 'script[type="application/ld+json"]').get_text())["@graph"]
        organization = next(node for node in graph if node["@type"] == "Organization")
        self.assertEqual(organization["url"], "https://fluctara.com/")
        self.assertIsNotNone(doc.select_one('nav a[href="/de/"][aria-current="page"]'))
        self.assertIsNotNone(
            doc.select_one('head link[rel="stylesheet"][href="/css/editions.css"]')
        )
        english = BeautifulSoup((self.out / "index.html").read_text(), "html.parser")
        self.assertIsNotNone(english.select_one('link[href="/css/editions.css"]'))
        for page in (english, doc):
            selector = one(page, 'nav[aria-label="Languages"][lang="en"]')
            notice = one(selector, 'span[translate="no"]').get_text()
            self.assertIn("the English text takes precedence", notice)
            self.assertIn("consent forms and contraindications stay in English", notice)
        self.assertIn("https://fluctara.com/de/", (self.out / "sitemap.xml").read_text())
        self.assertTrue((self.out / "assets/cards/de/home.png").is_file())

    def test_artifact_rejects_discovery_regressions(self) -> None:
        assemble(self.site, self.tables, self.offers, self.out)
        page = self.out / "index.html"
        sitemap = self.out / "sitemap.xml"
        urls = routes(self.site)
        source = page.read_text()
        for selector, error in [
            ('link[rel="canonical"]', "canonical"),
            ('link[hreflang="x-default"]', "alternatives"),
            ('meta[property="og:image"]', "share image"),
            ('meta[name="robots"]', "robots"),
        ]:
            with self.subTest(selector=selector):
                doc = BeautifulSoup(source, "html.parser")
                one(doc, selector).decompose()
                page.write_text(doc.decode(formatter=PAGE_FORMAT))
                with self.assertRaisesRegex(ValueError, error):
                    verify_artifact(self.out, urls, [], draft=False)
        page.write_text(source)
        xml = sitemap.read_text()
        entry = "<url><loc>https://fluctara.com/</loc></url>"
        for replacement in ("", entry * 2, entry.replace("https:", "http:")):
            sitemap.write_text(xml.replace(entry, replacement))
            with self.assertRaisesRegex(ValueError, "Sitemap"):
                verify_artifact(self.out, urls, [], draft=False)

    def add_page(self, route: str, source: Path) -> Path:
        folder = self.site / route.strip("/")
        folder.mkdir(parents=True)
        copy2(source, folder / "index.html")
        sitemap = self.site / "sitemap.xml"
        sitemap.write_text(
            sitemap.read_text().replace(
                "</urlset>", f"<url><loc>https://fluctara.com{route}</loc></url></urlset>"
            )
        )
        return folder / "index.html"

    def test_only_the_statistics_page_may_reach_the_application(self) -> None:
        statistics = ROOT / "docs/site/statistics/index.html"
        self.add_page("/statistics/", statistics)
        assemble(self.site, self.tables, self.offers, self.out)
        self.assertTrue((self.out / "statistics/index.html").is_file())
        english = BeautifulSoup((self.out / "index.html").read_text(), "html.parser")
        self.assertIsNone(english.select_one('link[href="/css/editions.css"]'))
        self.assertIsNone(english.select_one('nav[aria-label="Languages"]'))
        self.add_page("/elsewhere/", statistics)
        with self.assertRaisesRegex(ValueError, "^/elsewhere/: .*connect-src"):
            assemble(self.site, self.tables, self.offers, root_out := self.out.with_name("other"))
        self.assertFalse(root_out.exists())

    def test_modified_source_or_dictionary_needs_fresh_review(self) -> None:
        for path in [self.site / "index.html", self.tables / "de.json"]:
            with self.subTest(path=path):
                self.approve("de")
                with path.open("a") as stream:
                    stream.write("\n")
                with self.assertRaisesRegex(ValueError, "receipt is stale"):
                    assemble(self.site, self.tables, self.offers, self.out)
                self.assertFalse(self.out.exists())

    def test_changed_numbers_fail_even_with_matching_hashes(self) -> None:
        path = self.tables / "de.json"
        table = json.loads(path.read_text())
        key = next(key for key in table if key.startswith("These views pulse"))
        table[key] = table[key].replace("44", "88")
        path.write_text(json.dumps(table))
        self.approve("de")
        with self.assertRaisesRegex(ValueError, "Changed numerical value"):
            assemble(self.site, self.tables, self.offers, self.out)
        self.assertFalse(self.out.exists())

    def test_script_editions_keep_the_same_offer_and_checkout_language(self) -> None:
        route = "/programmes/instant-calm/"
        folder = self.site / route.strip("/")
        folder.mkdir(parents=True)
        copy2(ROOT / "docs/site" / route.strip("/") / "index.html", folder)
        sitemap = self.site / "sitemap.xml"
        sitemap.write_text(
            sitemap.read_text().replace(
                "</urlset>", f"<url><loc>https://fluctara.com{route}</loc></url></urlset>"
            )
        )
        self.approve("ru", "zh-Hans", "ja")
        assemble(self.site, self.tables, self.offers, self.out)
        for code, og, checkout in [
            ("ru", "ru_RU", "ru"),
            ("zh-Hans", "zh_CN", "zh"),
            ("ja", "ja_JP", "ja"),
        ]:
            with self.subTest(language=code):
                doc = BeautifulSoup(
                    (self.out / code / route.strip("/") / "index.html").read_text(), "html.parser"
                )
                self.assertEqual(one(doc, "h1").get_text(strip=True), "Instant Calm")
                self.assertEqual(one(doc, "html")["lang"], code)
                self.assertEqual(one(doc, 'meta[property="og:locale"]')["content"], og)
                self.assertEqual(one(doc, 'input[name="locale"]')["value"], checkout)
                self.assertIsNotNone(
                    doc.select_one(f'nav a[href="/{code}{route}"][aria-current="page"]')
                )
                self.assertTrue(
                    (self.out / "assets/cards" / code / "programmes--instant-calm.png").is_file()
                )

    def test_the_strings_to_translate_follow_the_assembly(self) -> None:
        page = self.add_page("/notice/", self.site / "index.html")
        page.write_text(
            "<!doctype html><html lang=en><head><title>Notice page</title></head><body>"
            "<p>German publication pending reviewed translation.</p>"
            "<footer><span>A German publication is pending.</span></footer></body></html>"
        )
        terms = re.compile(r"(<protected>)")
        found = strings(self.site, {"/notice/": Path("notice/index.html")}, terms)
        self.assertIn(SOURCE_LANGUAGE_NOTE, found)
        self.assertFalse(any("German publication" in text for text in found))
        self.assertIn("Notice page", found)

    def test_a_three_place_decimal_comma_is_not_read_as_a_thousands_group(self) -> None:
        self.assertEqual(numbers("p = 0,047"), ["0.047"])
        self.assertEqual(numbers("p = 0.047"), ["0.047"])
        self.assertEqual(numbers("10,000 users and 1 234,5 h"), ["10000", "1234.5"])
        terms = re.compile(r"(<protected>)")
        source = "Subgroup estimate (g = 0.36, p = 0.047, n = 8)."
        target = "Schätzung der Untergruppe (g = 0,36, p = 0,047, n = 8)."
        self.assertEqual(translated(source, {source: target}, terms), target)

    def test_a_doi_must_survive_translation_verbatim(self) -> None:
        terms = re.compile(r"(<protected>)")
        source = "(Sleep 44(7):zsaa296, DOI 10.1093/sleep/zsaa296): the effect was small."
        intact = "(Sleep 44(7):zsaa296, DOI 10.1093/sleep/zsaa296): účinok bol malý."
        self.assertEqual(translated(source, {source: intact}, terms), intact)
        for broken in (
            "(Spánok 44(7):zsaa296, DOI 10.1093/slep/zsaa296): účinok bol malý.",
            "(Sleep 44 (7): zsaa296, DOI 10.1093 / sleep / zsaa296): účinok bol malý.",
        ):
            with self.subTest(broken=broken), self.assertRaisesRegex(ValueError, "Lost identifier"):
                translated(source, {source: broken}, terms)

    def test_localised_dates_must_match_the_source_day_month_and_year(self) -> None:
        source = "Last updated: 23 November 2026"
        terms = re.compile(r"(<protected>)")
        correct = "最終更新：2026年11月23日"
        self.assertEqual(translated(source, {source: correct}, terms), correct)
        for wrong in ("2025年11月23日", "2026年12月23日", "2026年11月22日"):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "Changed numerical"):
                translated(source, {source: wrong}, terms)

    def test_card_wrap_uses_the_correct_script_face_and_respects_punctuation(self) -> None:
        for language, family, sample in [
            ("ja", "Noto Sans CJK JP", "音の「試聴」、位相と波形。音の構成を確認する。"),
            ("zh-Hans", "Noto Sans CJK SC", "试听《声音》，查看波形。了解音频的结构。"),
        ]:
            with self.subTest(language=language):
                font = card_font(language, 28)
                self.assertEqual(font.getname()[0], family)
                lines = wrap_cjk(sample, font, 160)
                self.assertGreater(len(lines), 1)
                self.assertEqual("".join(lines), sample)
                for line in lines:
                    self.assertLessEqual(font.getlength(line), 160)
                    self.assertNotIn(line[0], CJK_CLOSE)
                    self.assertNotIn(line[-1], CJK_OPEN)
