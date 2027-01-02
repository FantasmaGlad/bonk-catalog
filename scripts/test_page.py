#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import re
import unittest
from pathlib import Path

from catalog import checks
from catalog import page as catalog_page
from catalog.build import RUN_HOURS
from catalog.kept import STALE_DAYS
from fixtures import SOURCE

ROOT = Path(__file__).resolve().parents[1]
IMAGE = {
    "id": "t", "family": "f", "name": "T", "arch": "x86_64", "version": "1", "channel": "stable",
    "released": "2026-01-02", "homepage": "https://example.org/", "url": "https://example.org/t.iso", "media": "usb",
}


def cells(image, vault_names=None):
    row = catalog_page.image_row(image, vault_names or {})
    return dict(re.findall(r'<td data-label="([^"]+)">(.*?)</td>', row))


class Page(unittest.TestCase):
    def test_lists_every_image_with_its_publisher_link_and_no_script(self):
        catalog = {
            "sequence": 0,
            "expires_unix": 86400,
            "families": [{"id": "ubuntu", "name": "Ubuntu", "category": "ubuntu"}],
            "taxonomy": {"bases": [{"id": "debian", "en": "Debian", "fr": "Debian"},
                                   {"id": "ubuntu", "en": "Ubuntu <LTS>", "fr": "Ubuntu"}]},
            "images": [
                dict(SOURCE, version="26.04.1", released="2026-08-27", url="https://example.org/a.iso", size_bytes=10**9),
                {"id": "w", "family": "ubuntu", "name": "W", "arch": "x86_64", "version": "1",
                 "channel": "stable", "released": "2026-01-02",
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
        self.assertEqual(vault_page.count("vault: Ubuntu"), 1)
        update = {"family": "ubuntu", "version": "26.10", "where": "https://example.org/26.10/"}
        self.assertIn("ubuntu 26.10", catalog_page.index_page(catalog, [update]))


class FileLabels(unittest.TestCase):
    def test_shows_the_decoded_file_name_and_keeps_the_encoded_link(self):
        image = dict(IMAGE, url="https://example.org/tiny10%20x64%2023h2.iso")
        row = catalog_page.image_row(image, {})
        self.assertIn('href="https://example.org/tiny10%20x64%2023h2.iso"', row)
        self.assertIn(">tiny10 x64 23h2.iso</a>", row)


class Rows(unittest.TestCase):
    def test_the_release_date_and_the_channel_are_shown(self):
        shown = {channel: cells(dict(IMAGE, channel=channel)) for channel in checks.CHANNELS}
        self.assertEqual(shown["stable"]["Released"], "2026-01-02")
        self.assertEqual({channel: row["Status"] for channel, row in shown.items()}, {
            "lts": "Long-term support",
            "stable": "Current",
            "end_of_life": "<strong>End of life</strong>",
            "archive": "<strong>End of life, archived</strong>",
        })

    def test_the_note_is_shown_under_the_name_escaped(self):
        shown = cells(dict(IMAGE, note="Ends <script>now</script> & \"then\"."))["System"]
        self.assertTrue(shown.startswith('<a href="https://example.org/">T</a><span class="note">'))
        self.assertIn("Ends &lt;script&gt;now&lt;/script&gt; &amp; &quot;then&quot;.", shown)
        self.assertNotIn("note", cells(IMAGE)["System"])

    def test_every_publisher_text_is_escaped(self):
        hostile = '"><img src=x>'
        image = dict(IMAGE, **{key: hostile for key in ("name", "version", "edition", "arch", "released", "status", "url", "homepage")})
        self.assertNotIn("<img", catalog_page.image_row(image, {}))

    def test_an_image_says_what_it_starts_from(self):
        optical = {"usb_boot": False, "media": "optical"}
        cases = (
            ({}, "USB drive, disc"),
            ({"vault_family": "u"}, "USB drive, disc, vault: Ubuntu"),
            ({"url": "https://h/a.img.xz"}, "USB drive"),
            ({"url": "https://h/a.img.xz", "media": "sd"}, "SD card"),
            (optical, "disc"),
            (dict(optical, vault_family="u"), "disc"),
            (dict(optical, vault=True), "disc, vault"),
            (dict(optical, vault=True, vault_family="u"), "disc, vault: Ubuntu"),
            (dict(optical, hybrid=True), "USB drive (hybrid), disc"),
        )
        for fields, expected in cases:
            with self.subTest(fields):
                self.assertEqual(cells(dict(IMAGE, **fields), {"u": "Ubuntu"})["Starts from"], expected)

    def test_an_entry_without_a_file_or_a_medium_leads_to_its_publisher(self):
        page = {key: value for key, value in IMAGE.items() if key != "url"} | {"official_page": "https://h/get"}
        self.assertEqual(cells(page)["Starts from"], "USB drive")
        named = dict(IMAGE, url="https://h.org/download?id=7", file_name="a.iso")
        self.assertIn("disc", cells(named)["Starts from"])
        del page["media"]
        self.assertEqual(cells(page)["Starts from"], "publisher's page only")


class Texts(unittest.TestCase):
    def page(self, updates=()):
        official = {key: value for key, value in IMAGE.items() if key != "url"} | {"official_page": "https://h/get"}
        images = [dict(IMAGE, status="online"), dict(IMAGE, id="u", status="stale", checked="2026-01-01"), official]
        return catalog_page.index_page({
            "sequence": 0, "expires_unix": 0, "images": images,
            "families": [{"id": "f", "name": "F", "category": "debian"}],
        }, updates)

    def test_downloads_and_official_pages_are_counted_apart(self):
        self.assertIn("2 images to download, 1 entry with the publisher's page only, 1 system", self.page())

    def test_the_period_shown_is_the_one_of_the_schedule(self):
        workflow = (ROOT / ".github/workflows/publish.yml").read_text()
        hours = [int(hour) for hour in re.search(r'cron: "\d+ ([\d,]+) \* \* \*"', workflow)[1].split(",")]
        gaps = {(after - before) % 24 for before, after in zip(hours, hours[1:] + hours[:1])}
        self.assertEqual(gaps, {RUN_HOURS})
        self.assertIn(f"read every {RUN_HOURS} hours", self.page())
        self.assertIn(f"Every {RUN_HOURS} hours", (ROOT / "README.md").read_text())

    def test_stale_is_defined_with_its_removal(self):
        page = self.page()
        self.assertIn("1 online, 1 stale", page)
        self.assertIn(f"removed after {STALE_DAYS} days", page)

    def test_newer_releases_are_described_without_a_promise(self):
        page = self.page([{"family": "f", "version": "2", "where": "https://h/2/"}])
        self.assertIn("<h2>Newer releases at publishers</h2>", page)
        self.assertNotRegex(page, "(?i)not yet|daily|can write")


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
