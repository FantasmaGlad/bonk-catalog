#!/usr/bin/env python3
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def test_nothing_is_generated_when_the_previous_catalog_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "v2"
            argv = ["generate.py", "--output", str(output), "--bonk", folder, "--previous", "https://c/catalog.json"]
            with mock.patch("sys.argv", argv), mock.patch.object(generate, "key_files", return_value=[]), \
                    mock.patch.object(generate, "previous_catalog", return_value=None) as previous, \
                    mock.patch.object(generate, "build") as build:
                self.assertEqual(generate.main(), 1)
            previous.assert_called_once_with(["https://c/catalog.json"], [])
            build.assert_not_called()
            self.assertFalse((output / "catalog.json").exists())


if __name__ == "__main__":
    unittest.main()
