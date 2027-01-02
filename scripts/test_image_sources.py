#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import json
import tempfile
import unittest
from pathlib import Path

from catalog.image_sources import expand, image_sources
from catalog.network import SourceError
from catalog.sources import resolve
from fixtures import HASH_A, HASH_B

SOURCE = {
    "id": "fedora-${edition}-${arch}",
    "name": "Fedora",
    "channel": "stable",
    "base": "https://dl.fedoraproject.org/pub/fedora/linux/releases/43/${dir}/${arch}/iso/",
    "pattern": "Fedora-${file}-Live-(\\d{2})-1\\.\\d+\\.${arch}\\.iso",
    "sums": "Fedora-${file}-43-1.6-${arch}-CHECKSUM",
    "signature": {"suffix": "", "signer": "${signer}"},
    "kind": "live",
    "media": "usb",
}


def variant(**fields):
    base = {"edition": "kde", "arch": "x86_64", "dir": "KDE", "file": "KDE", "signer": "C6E319C3"}
    base.update(fields)
    return base


class Expand(unittest.TestCase):
    def test_one_image_per_variant_with_placeholders_filled(self):
        images = expand(dict(SOURCE, variants=[variant(), variant(arch="aarch64", desktop="kde")]), "fedora.json")
        self.assertEqual([image["id"] for image in images], ["fedora-kde-x86_64", "fedora-kde-aarch64"])
        second = images[1]
        self.assertEqual(second["base"], "https://dl.fedoraproject.org/pub/fedora/linux/releases/43/KDE/aarch64/iso/")
        self.assertEqual(second["pattern"], "Fedora-KDE-Live-(\\d{2})-1\\.\\d+\\.aarch64\\.iso")
        self.assertEqual(second["signature"], {"suffix": "", "signer": "C6E319C3"})
        self.assertEqual(second["desktop"], "kde")
        self.assertNotIn("variants", second)
        self.assertNotIn("${", json.dumps(images))

    def test_a_source_without_variants_is_unchanged(self):
        plain = {"id": "debian", "pattern": "debian-(\\d+)\\.iso"}
        self.assertEqual(expand(plain, "debian.json"), [plain])

    def test_mistakes_are_refused(self):
        cases = {
            "missing value": dict(SOURCE, variants=[{"edition": "kde", "arch": "x86_64"}]),
            "empty list": dict(SOURCE, variants=[]),
            "not a list": dict(SOURCE, variants={"edition": "kde"}),
            "not an object": dict(SOURCE, variants=["kde"]),
            "names its family": dict(SOURCE, variants=[variant(family="fedora")]),
            "nested variants": dict(SOURCE, variants=[variant(variants=[])]),
        }
        for name, source in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                expand(source, "fedora.json")


class Loading(unittest.TestCase):
    def test_variants_are_expanded_when_the_sources_are_read(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "sources/images").mkdir(parents=True)
            (Path(root) / "sources/families.json").write_text(json.dumps([{"id": "fedora"}]))
            (Path(root) / "sources/images/fedora.json").write_text(
                json.dumps([dict(SOURCE, variants=[variant(), variant(edition="xfce", file="Xfce")])])
            )
            images = image_sources(root)
        self.assertEqual([(i["id"], i["family"]) for i in images],
                         [("fedora-kde-x86_64", "fedora"), ("fedora-xfce-x86_64", "fedora")])


class PublisherPages(unittest.TestCase):
    CARD = (
        '<article><time datetime="2023-0{day}-01">2023-0{day}-01</time>{sums}'
        '<a href="https://ftp.halifax.rwth-aachen.de/blackarch/iso/blackarch-linux-{edition}-2023.0{day}.01-x86_64.iso">'
        "</a></article>"
    )

    def read(self, image_id, pages):
        source = next(s for s in image_sources(Path(__file__).resolve().parents[1]) if s["id"] == image_id)
        return resolve(source, fetch=pages.__getitem__, stat=lambda url: (5, "2026-01-01"),
                       compute=lambda *_: self.fail("must not download"))

    def cards(self, slim, netinst):
        sums = lambda value: f'<button title="Copy SHA-256 {value}">' if value else ""
        return {"https://www.blackarch.org/downloads.html":
                self.CARD.format(day=5, edition="slim", sums=sums(slim))
                + self.CARD.format(day=4, edition="netinst", sums=sums(netinst))}

    def test_each_card_gives_its_own_hash_and_date(self):
        pages = self.cards(HASH_A, HASH_B)
        found = [self.read(f"blackarch-{edition}-x86_64", pages) for edition in ("slim", "netinst")]
        self.assertEqual([(image["sha256"], image["released"]) for image in found],
                         [(HASH_A, "2023-05-01"), (HASH_B, "2023-04-01")])

    def test_a_card_without_a_hash_never_takes_its_neighbours(self):
        with self.assertRaises(SourceError):
            self.read("blackarch-slim-x86_64", self.cards(None, HASH_B))
        with self.assertRaises(SourceError):
            self.read("blackarch-netinst-x86_64", self.cards(HASH_A, None))

    def test_the_hash_of_a_mirrored_image_comes_from_its_publisher(self):
        pages = {
            "https://www.caine-live.net/download.html":
                '<h2>CAINE 15.0 "Lumen"</h2>\n<p class="buttons"><a class="button" href="https://m/caine/caine15.iso">',
            "https://www.caine-live.net/Downloads/caine15.iso.sha256.txt": f"{HASH_A}  caine15.iso",
        }
        image = self.read("caine-x86_64", pages)
        self.assertEqual((image["version"], image["url"], image["sha256"]), ("15.0", "https://m/caine/caine15.iso", HASH_A))


if __name__ == "__main__":
    unittest.main()
