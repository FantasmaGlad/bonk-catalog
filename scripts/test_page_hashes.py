#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import unittest

from catalog import network, signatures, sources
from fixtures import BARE_SOURCE, HASH_A, HASH_B

SHA512 = "c" * 128
SIGNER = "F" * 40


class PageHashes(unittest.TestCase):
    def resolve(self, source, pages=None, raw=None, previous=None, **reads):
        return sources.resolve(
            dict(BARE_SOURCE, **source), fetch=(pages or {}).__getitem__, stat=lambda _: (5, "2026-01-02"),
            fetch_raw=(raw or {}).__getitem__, previous=previous, **reads,
        )

    def test_a_sha512_the_publisher_writes_in_its_page_is_checked_while_computing(self):
        source = {
            "page": "https://p/get", "url_template": "https://mirror/{file}",
            "pattern": r"(?P<file>m-(?P<version>\d+)\.iso)\.sha512: (?P<sha512>[0-9a-f]{128})",
        }
        asked = []
        compute = lambda *args: asked.append(args) or HASH_B
        image = self.resolve(source, {"https://p/get": f"m-10.iso.sha512: {SHA512}"}, compute=compute)
        self.assertEqual((image["url"], image["sha256"]), ("https://mirror/m-10.iso", HASH_B))
        self.assertEqual(asked, [("https://mirror/m-10.iso", "sha512", SHA512)])

    def test_a_page_hash_that_names_no_file_is_checked_against_the_download_once(self):
        source = {
            "page": "https://p/check", "url_template": "https://mirror/z-{version}.iso", "hash_names_no_file": True,
            "pattern": r"Z (?P<version>[\d.]+): (?P<sha256>[0-9a-f]{64})",
        }
        pages, asked = {"https://p/check": f"Z 18.2: {HASH_A}"}, []
        compute = lambda *args: asked.append(args) or HASH_A
        self.assertEqual(self.resolve(source, pages, compute=compute)["sha256"], HASH_A)
        known = {"url": "https://mirror/z-18.2.iso", "size_bytes": 5, "sha256": HASH_A}
        self.assertEqual(self.resolve(source, pages, previous=known, compute=compute)["sha256"], HASH_A)
        self.resolve(source, pages, previous=dict(known, sha256=HASH_B), compute=compute)
        self.assertEqual(asked, [("https://mirror/z-18.2.iso", "sha256", HASH_A)] * 2)

    def test_a_kept_hash_is_checked_again_once_its_publisher_lists_another(self):
        page = {
            "page": "https://p/get", "url_template": "https://mirror/{file}",
            "pattern": r"(?P<file>m-(?P<version>\d+)\.iso)\.sha512: (?P<sha512>[0-9a-f]{128})",
        }
        beside = {"page": "https://p/get", "pattern": r"https://p/m-(?P<version>\d+)\.iso", "verify_suffix": ".md5"}
        listed = {"base": "https://p/", "sums": "SUMS", "pattern": r"m-(\d+)\.iso"}
        for source, pages_of, digits in (
            (page, lambda digest: {"https://p/get": f"m-10.iso.sha512: {digest}"}, 128),
            (beside, lambda digest: {"https://p/get": "https://p/m-10.iso", "https://p/m-10.iso.md5": f"{digest}  m-10.iso"}, 32),
            (listed, lambda digest: {"https://p/SUMS": f"{digest}  m-10.iso"}, 128),
        ):
            asked = []
            compute = lambda *args: asked.append(args) or HASH_B
            first = self.resolve(source, pages_of("c" * digits), compute=compute)
            for digest, downloads in (("c", 1), ("d", 2)):
                image = self.resolve(source, pages_of(digest * digits), previous=first, compute=compute)
                self.assertEqual((image["sha256"], len(asked)), (HASH_B, downloads), source)
            self.assertEqual(asked[-1][2], "d" * digits)
            unproved = {key: value for key, value in first.items() if key != "checked_with"}
            self.resolve(source, pages_of("c" * digits), previous=unproved, compute=compute)
            self.assertEqual(len(asked), 3)

    def test_a_kept_hash_is_checked_again_once_the_image_has_another_signature(self):
        source = {
            "page": "https://p/list", "url_prefix": "https://p/", "pattern": r"(?P<url>n-(?P<version>\d+)\.iso)",
            "signature": {"image_suffix": ".sig", "signer": SIGNER},
        }
        asked = []
        compute = lambda url, signed: asked.append(signed.signature) or HASH_A
        raw = {"https://p/list": b"n-7.iso", "https://p/n-7.iso.sig": b"sig"}
        first = self.resolve(source, raw=raw, compute=compute)
        self.resolve(source, raw=raw, previous=first, compute=compute)
        self.resolve(source, raw=raw | {"https://p/n-7.iso.sig": b"new"}, previous=first, compute=compute)
        self.assertEqual(asked, [b"sig", b"new"])

    def test_the_signature_of_the_image_itself_is_checked_while_computing(self):
        source = {
            "page": "https://p/list", "url_prefix": "https://p/", "pattern": r"(?P<url>n-(?P<version>\d+)\.iso)",
            "signature": {"image_suffix": ".sig", "signer": SIGNER},
        }
        raw, asked = {"https://p/list": b"n-7.iso", "https://p/n-7.iso.sig": b"sig"}, []

        def compute(url, signed):
            asked.append((url, type(signed), signed.signature, signed.signer))
            return HASH_A

        self.assertEqual(self.resolve(source, raw=raw, compute=compute)["sha256"], HASH_A)
        self.assertEqual(asked, [("https://p/n-7.iso", signatures.SignedDownload, b"sig", SIGNER)])

    def test_a_signed_list_beside_the_image_or_at_its_own_address_is_verified(self):
        for hash_file, address in (
            ({"hash_suffix": ".DIGESTS"}, "https://p/q-4.iso.DIGESTS"),
            ({"hash_template": "https://master/SUMS-{version}"}, "https://master/SUMS-4"),
        ):
            source = {
                "page": "https://p/list", "url_prefix": "https://p/", "pattern": r"(?P<url>q-(?P<version>\d+)\.iso)",
                "signature": {"suffix": ".asc", "signer": SIGNER}, **hash_file,
            }
            raw = {"https://p/list": b"q-4.iso", address: f"{HASH_A} *q-4.iso".encode(), address + ".asc": b"sig"}
            seen = []
            image = self.resolve(source, raw=raw, verify=lambda *args: seen.append(args) or args[0])
            self.assertEqual((image["sha256"], seen), (HASH_A, [(raw[address], b"sig", SIGNER)]))

            def refuse(*_):
                raise network.SourceError("hash file not signed")

            with self.assertRaises(network.SourceError):
                self.resolve(source, raw=raw, verify=refuse)


if __name__ == "__main__":
    unittest.main()
