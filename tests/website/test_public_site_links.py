# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Packaged website link regression tests
"""Check that the published pages name only targets that a visitor can reach."""

import shutil
import tempfile
import unittest
from pathlib import Path

from bs4 import BeautifulSoup
from tools.public_atlas_addresses import FOLDER
from tools.public_site_links import check_links

SITE = Path(__file__).resolve().parents[2] / "docs/site"


class ArtifactLinksTest(unittest.TestCase):
    """The link check on small sites with one known fault, and on the published one."""

    def test_simulation_guide_reaches_the_released_manual(self) -> None:
        """Both synthetic cards must lead to the manual entry available beside Pages."""
        page = SITE / "sensory/devices/signals/index.html"
        doc = BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")
        for model in ("synthetic_hr", "synthetic_eeg"):
            with self.subTest(model):
                source = doc.select_one(f"article:has(#{model}) .ref-sources a")
                assert source is not None
                self.assertEqual(source.get("href"), "https://fluctara.com/manual/")
                self.assertIn("Device Integration", source.get_text())
        check_links(SITE)

    def test_navigation_files_and_fragments(self) -> None:
        """Files, encoded fragments and addresses that only search engines see are followed."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "index.html"
            topic = root / "topic"
            topic.mkdir()
            (topic / "index.html").write_text(
                '<link rel="canonical" href="/topic/"><h1 id="á">Topic</h1>'
            )
            home.write_text(
                '<a href="topic/?x=1#%C3%A1">Topic</a><a href="https://example.com/">Elsewhere</a>'
            )
            self.assertEqual(check_links(root), (2, 2))
            home.write_text('<a href="topic/#removed">Topic</a><img src="missing.png">')
            with self.assertRaises(ValueError) as caught:
                check_links(root)
            self.assertIn("missing /topic/#removed", str(caught.exception))
            self.assertIn("missing /missing.png", str(caught.exception))
            home.write_text('<link rel="alternate" href="/topic/">')
            with self.assertRaisesRegex(ValueError, "no navigation path"):
                check_links(root)

    def test_only_the_address_of_the_released_manual_may_lead_out_of_the_build(self) -> None:
        """The manual is published apart from the site; every other missing path is a fault."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "index.html"
            home.write_text(
                '<a href="https://fluctara.com/manual/">Manual</a><a href="/manual/#x">Again</a>'
            )
            self.assertEqual(check_links(home.parent), (1, 2))
            for guess in ("/manual/0.4.1/", "/manual", "/manual/../manuals/"):
                home.write_text(f'<a href="{guess}">Manual</a>')
                with self.assertRaisesRegex(ValueError, "missing /manual"):
                    check_links(home.parent)

    def test_a_view_that_no_script_of_the_atlas_answers_is_a_broken_link(self) -> None:
        """Change one real link of the published atlas at a time."""
        for page, link, broken in (
            (
                "index.html",
                "./body.html#structure/female/heart",
                "body.html#structure/female/stomach",
            ),
            ("body.html", "./conditions.html#blood", "conditions.html#plasma"),
            ("body.html", "./index.html#wet-skin", "index.html#dry-skin"),
        ):
            with self.subTest(broken), tempfile.TemporaryDirectory() as tmp:
                site = Path(tmp) / "site"
                shutil.copytree(SITE, site)
                source = site / FOLDER / page
                text = source.read_text(encoding="utf-8")
                self.assertIn(link, text)
                source.write_text(text.replace(link, f"./{broken}"), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, broken):
                    check_links(site)

    def test_section_addresses_and_sensory_meshes(self) -> None:
        """Recognise a reference height and a 3D mesh without decoding script fragments."""
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            shutil.copytree(SITE, site)
            source = site / FOLDER / "index.html"
            valid = ("./body.html#hra1/male/18314", "../sensory/#structure/female/uterus")
            invalid = (
                "./body.html#hra1/male/18315",
                "./body.html#structure/female/%68eart",
                "../sensory/#structure/male/uterus",
            )
            links = "".join(f'<a href="{url}">Link</a>' for url in (*valid, *invalid))
            html = source.read_text(encoding="utf-8")
            source.write_text(html.replace("</body>", links + "</body>"), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                check_links(site)
            errors = str(caught.exception).splitlines()
            self.assertEqual(len(errors), len(invalid))
            for url in invalid:
                self.assertTrue(any(e.endswith(url.lstrip(".")) for e in errors), errors)

    def test_links_require_the_actual_structure_table_for_the_selected_reference(self) -> None:
        """A missing or truncated pack cannot provide a view for a real sensory link."""
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            (site / "sensory").mkdir()
            (site / "sensory/index.html").write_text('<html lang="en-GB"></html>')
            (site / "js").mkdir()
            model = site / "js/sensory-female-data.js"
            link = '<a href="/sensory/#structure/female/uterus">View</a>'
            (site / "index.html").write_text(link)
            with self.assertRaisesRegex(ValueError, "missing /sensory/#structure/female/uterus"):
                check_links(site)
            model.write_text('export const layers = [\n  {"key": "uterus"}\n]')
            with self.assertRaisesRegex(ValueError, "Incomplete layer table in sensory-female"):
                check_links(site)
            shutil.copy2(SITE / "js" / model.name, model)
            self.assertEqual(check_links(site), (2, 1))

    def test_only_translated_atlas_pages_with_their_viewers_answer_view_addresses(self) -> None:
        """Carry over each real viewer's routes without accepting arbitrary fragment prefixes."""
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            (site / FOLDER).mkdir()
            (site / "sensory").mkdir()
            (site / "sk" / FOLDER).mkdir(parents=True)
            (site / "sk/sensory").mkdir()
            (site / "sk/js").mkdir()
            shutil.copytree(SITE / "js", site / "js")
            shutil.copy2(site / "js/sensory-map.js", site / "sk/js")
            script_sets = {
                f"{FOLDER}/body.html": ("/js/atlas-body-sections.js", "/js/atlas-body.js"),
                f"{FOLDER}/conditions.html": ("/js/atlas-conditions.js",),
                f"{FOLDER}/index.html": ("/js/atlas-index.js",),
                "sensory/index.html": ("/js/sensory-data.js", "/sk/js/sensory-map.js"),
            }
            for route, scripts in script_sets.items():
                (site / route).write_text('<html lang="en-GB"></html>')
                tags = "".join(f'<script src="{script}" defer></script>' for script in scripts)
                (site / "sk" / route).write_text(f'<html lang="sk">{tags}</html>')

            home = site / "index.html"
            valid = (
                f"/sk/{FOLDER}/body.html#structure/female/heart",
                f"/sk/{FOLDER}/body.html#hra1/male/18314",
                f"/sk/{FOLDER}/conditions.html#blood",
                f"/sk/{FOLDER}/#wet-skin",
                "/sk/sensory/#structure/female/uterus",
            )
            links = "".join(f'<a href="{url}">Link</a>' for url in valid)
            home.write_text(links)
            self.assertEqual(check_links(site), (9, len(valid) + 6))

            other = site / "sk/sensory/guide.html"
            shutil.copy2(other.with_name("index.html"), other)
            home.write_text(
                links + '<a href="/sk/sensory/guide.html#structure/female/uterus">Go</a>'
            )
            with self.assertRaisesRegex(ValueError, "missing /sk/sensory/guide.html#structure"):
                check_links(site)

            invalid = (
                f"/sk/{FOLDER}/body.html#structure/female/%68eart",
                f"/sk/{FOLDER}/body.html#hra1/male/18315",
                f"/sk/{FOLDER}/conditions.html#wet-skin",
                f"/sk/{FOLDER}/#unknown",
                "/sk/sensory/#structure/male/uterus",
            )
            home.write_text(links + "".join(f'<a href="{url}">Link</a>' for url in invalid))
            with self.assertRaises(ValueError) as caught:
                check_links(site)
            self.assertEqual(
                set(str(caught.exception).splitlines()),
                {f"index.html: missing {url}" for url in invalid},
            )

            home.write_text(links)
            translated = site / "sk" / FOLDER / "body.html"
            body = translated.read_text()
            for altered in (
                body.replace('lang="sk"', 'lang="fr"'),
                body.replace("atlas-body.js", "atlas-index.js"),
                body.replace("atlas-body-sections.js", "atlas-conditions.js"),
                body.replace("defer", "async"),
            ):
                with self.subTest(page=altered):
                    translated.write_text(altered)
                    with self.assertRaisesRegex(ValueError, "missing .*/body.html#structure"):
                        check_links(site)
