#!/usr/bin/env python3
import json
import tempfile
import unittest
from pathlib import Path

from catalogue.image_sources import expand, image_sources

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


if __name__ == "__main__":
    unittest.main()
