# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Packaged website link regression tests
import tempfile
import unittest
from pathlib import Path

from tools.public_site_links import check_links


class ArtifactLinksTest(unittest.TestCase):
    def test_navigation_files_and_fragments(self) -> None:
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
