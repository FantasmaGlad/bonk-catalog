#!/usr/bin/env python3
import unittest

from catalog import page as catalog_page
from fixtures import SOURCE


class Page(unittest.TestCase):
    def test_lists_every_image_with_its_publisher_link_and_no_script(self):
        catalog = {
            "sequence": 0,
            "expires_unix": 86400,
            "families": [{"id": "ubuntu", "name": "Ubuntu", "category": "ubuntu"}],
            "taxonomy": {"bases": [{"id": "debian", "en": "Debian", "fr": "Debian"},
                                   {"id": "ubuntu", "en": "Ubuntu <LTS>", "fr": "Ubuntu"}]},
            "images": [
                dict(SOURCE, version="26.04.1", url="https://example.org/a.iso", size_bytes=10**9),
                {"id": "w", "family": "ubuntu", "name": "W", "arch": "x86_64", "version": "1",
                 "homepage": "https://example.org/", "official_page": "https://example.org/get"},
            ],
        }
        page = catalog_page.index_page(catalog)
        self.assertIn('href="https://example.org/a.iso"', page)
        self.assertIn('href="https://example.org/get"', page)
        self.assertIn("<h2>Ubuntu &lt;LTS&gt;</h2>", page)
        self.assertNotIn("<h2>Debian</h2>", page)
        self.assertIn("1970-01-02", page)
        self.assertIn("stale, last read 1970-01-01", catalog_page.index_page(dict(catalog, images=[dict(catalog["images"][0], status="stale", checked="1970-01-01")])))
        self.assertNotIn("<script", page)
        recognized = dict(catalog["images"][0], vault_family="ubuntu")
        vault_page = catalog_page.index_page(
            dict(catalog, images=[recognized, dict(recognized, id="x", url="https://example.org/x.iso", vault_family=None)],
                 vault_families=[{"id": "ubuntu", "name": "Ubuntu"}])
        )
        self.assertIn("1 of 2 ISO images", vault_page)
        self.assertIn("<td>Ubuntu</td>", vault_page)
        self.assertIn("<td>not recognized</td>", vault_page)
        update = {"family": "ubuntu", "version": "26.10", "where": "https://example.org/26.10/"}
        self.assertIn("ubuntu 26.10", catalog_page.index_page(catalog, [update]))


class FileLabels(unittest.TestCase):
    def test_shows_the_decoded_file_name_and_keeps_the_encoded_link(self):
        image = {"id": "t", "name": "T", "arch": "x86_64", "version": "1", "homepage": "https://example.org/",
                 "url": "https://example.org/tiny10%20x64%2023h2.iso"}
        row = catalog_page.image_row(image, {})
        self.assertIn('href="https://example.org/tiny10%20x64%2023h2.iso"', row)
        self.assertIn(">tiny10 x64 23h2.iso</a>", row)


class VaultRate(unittest.TestCase):
    def test_the_rate_counts_the_isos_of_the_catalog(self):
        images = [
            {"id": "live", "url": "https://h/live.iso", "vault_family": "debian_live"},
            {"id": "bsd", "url": "https://h/bsd.iso"},
            {"id": "arm", "url": "https://h/arm.img.xz"},
        ]
        self.assertEqual(catalog_page.summary({"images": images}), (1, 2))


class Sizes(unittest.TestCase):
    def test_megabytes_under_a_gigabyte(self):
        self.assertEqual(catalog_page.size_label(17_350_656), "17 MB")
        self.assertEqual(catalog_page.size_label(400), "1 MB")
        self.assertEqual(catalog_page.size_label(8_191_000_000), "8.2 GB")


if __name__ == "__main__":
    unittest.main()
