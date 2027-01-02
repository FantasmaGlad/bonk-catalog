#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import generate
from fixtures import SOURCE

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

    def test_a_shared_link_shows_the_title_the_description_and_a_published_image(self):
        root = Path(generate.__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "v2"
            output.mkdir()
            generate.write_site(root, output, CATALOG, [], [])
            page = (output.parent / "index.html").read_text()
            tags = dict(re.findall(r'<meta (?:name|property)="([^"]+)" content="([^"]*)">', page))
            self.assertEqual(tags["og:title"], re.search("<title>(.*?)</title>", page)[1])
            self.assertEqual(tags["og:description"], tags["description"])
            self.assertEqual(tags["og:url"], re.search(r'rel="canonical" href="([^"]+)"', page)[1])
            self.assertEqual(tags["twitter:card"], "summary_large_image")
            name = tags["og:image"].removeprefix(tags["og:url"])
            self.assertEqual((output.parent / name).read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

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

    def test_a_source_whose_hash_comes_from_a_mirror_stops_the_generation(self):
        source, printed = dict(SOURCE, homepage="https://ubuntu.com/", base="https://mirror.net/"), io.StringIO()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(generate, "image_sources", return_value=[source]), \
                mock.patch("sys.argv", ["generate.py", "--output", f"{folder}/v2", "--bonk", folder]), \
                mock.patch.object(generate, "bench_errors", return_value=[]), \
                mock.patch.object(generate, "build", side_effect=AssertionError("built")), contextlib.redirect_stderr(printed):
            self.assertEqual(generate.main(), 1)
        self.assertEqual(printed.getvalue(), f"INVALID image {SOURCE['id']}: unsigned hash read on mirror.net, not on the publisher's site\n")

    def test_a_pinned_key_about_to_expire_is_among_the_failures(self):
        due = [{"id": "F" * 40, "error": "pinned key of X expires on 2027-01-01"}]
        image = {"id": "a", "url": "https://a/"}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(generate, "expiring_keys", return_value=due), \
                mock.patch("sys.argv", ["generate.py", "--output", f"{folder}/v2", "--bonk", folder]), \
                mock.patch.object(generate, "build", return_value=({"images": [image]}, [])), \
                mock.patch.object(generate, "write_site") as write_site, contextlib.redirect_stderr(io.StringIO()), \
                contextlib.redirect_stdout(io.StringIO()):
            Path(folder, "vault-families.json").write_text("[]")
            self.assertEqual(generate.main(), 0)
        self.assertEqual(write_site.call_args.args[-1], due)


if __name__ == "__main__":
    unittest.main()
