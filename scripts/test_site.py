#!/usr/bin/env python3
import re
import tempfile
import unittest
from pathlib import Path

import generate

CATALOG = {"sequence": 0, "expires_unix": 0, "families": [], "taxonomy": {"bases": []}, "images": []}


class Site(unittest.TestCase):
    def test_robots_names_a_sitemap_that_lists_the_canonical_page(self):
        root = Path(generate.__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "v2"
            output.mkdir()
            generate.write_site(root, output, CATALOG, [], [])
            site = output.parent
            canonical = re.search(r'<link rel="canonical" href="([^"]+)">', (site / "index.html").read_text())[1]
            self.assertIn(f"Sitemap: {canonical}sitemap.xml\n", (site / "robots.txt").read_text())
            self.assertIn(f"<loc>{canonical}</loc>", (site / "sitemap.xml").read_text())


if __name__ == "__main__":
    unittest.main()
