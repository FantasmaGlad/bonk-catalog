#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import json
import unittest
from pathlib import Path

from catalog.image_sources import image_sources
from catalog.provenance import provenance_errors
from fixtures import BARE_SOURCE

ROOT = Path(__file__).resolve().parents[1]
SIGNER = "F" * 40
PAGE = r"(?P<url>https://\S+-(?P<version>\d+)\.iso)"


class HashSites(unittest.TestCase):
    def errors(self, sites=None, **source):
        return provenance_errors([dict(BARE_SOURCE, homepage="https://www.system.org/", **source)], sites or {})

    def test_an_unsigned_hash_comes_from_the_publisher(self):
        for source in (
            {"base": "https://cdn.system.org/1/", "sums": "SUMS"},
            {"page": "https://system.org/get", "pattern": PAGE, "hash_suffix": ".sha256"},
            {"page": "https://system.org/get", "pattern": "(?P<sha256>x)", "url_template": "https://mirror.net/{version}"},
            {"page": "https://system.org/get", "pattern": PAGE, "url_prefix": "https://mirror.net/",
             "hash_replace": ["mirror.net", "https://dl.system.org/"], "hash_suffix": ".sha256"},
            {"official_page": "https://elsewhere.net/"},
            {"fwlink": 1},
        ):
            self.assertEqual(self.errors(**source), [], source)

    def test_an_unsigned_hash_on_a_mirror_is_refused(self):
        for source in (
            {"base": "https://mirror.net/1/", "sums": "SUMS"},
            {"folders": "https://mirror.net/", "sums_pattern": "SUMS"},
            {"page": "https://mirror.net/1/", "pattern": PAGE, "url_prefix": "https://mirror.net/1/", "hash_suffix": ".sha256"},
            {"page": "https://system.org/get", "pattern": PAGE, "url_prefix": "https://mirror.net/1/", "verify_suffix": ".md5"},
            {"page": "https://system.org/get", "pattern": PAGE, "url_prefix": "https://mirror.net/1/"},
            {"page": "https://system.org/get", "pattern": PAGE, "hash_template": "https://mirror.net/{version}.sha256"},
            {"page": "https://system.org/get", "pattern": PAGE, "url_prefix": "https://dl.system.org/",
             "hash_replace": ["dl.system.org", "https://mirror.net"], "hash_suffix": ".sha256"},
            {"page": "https://system.org/get", "pattern": PAGE, "url_prefix": "https://mirror.net/1/",
             "hash_replace": ["[^/]+$", ""], "verify_suffix": "MD5"},
            {"page": "https://system.org/get", "pattern": PAGE, "url_prefix": "https://mirror.net/1/",
             "hash_replace": ["/(x)$", "/sums/\\1"], "hash_suffix": ".sha256"},
            {"direct": "https://mirror.net/a.iso"},
        ):
            self.assertEqual(self.errors(**source), ["image r: unsigned hash read on mirror.net, not on the publisher's site"], source)

    def test_a_signature_or_a_site_the_publisher_names_admits_it(self):
        source = {"base": "https://mirror.net/1/", "sums": "SUMS"}
        self.assertEqual(self.errors(signature={"suffix": ".asc", "signer": SIGNER}, **source), [])
        self.assertEqual(self.errors({"mirror.net": "https://system.org/"}, **source), [])

    def test_a_signature_no_reading_checks_is_refused(self):
        source = {"page": "https://mirror.net/get", "pattern": "(?P<sha256>x)", "signature": {"suffix": ".asc", "signer": SIGNER}}
        self.assertEqual(self.errors(**source), ["image r: its page gives the hash, no signature is checked"])


class Declarations(unittest.TestCase):
    def test_the_origins_of_a_key_are_two_https_pages(self):
        source = dict(BARE_SOURCE, base="https://h/", sums="S")
        for origins, valid in ((["https://a/", "https://b/"], True), (["https://a/"], False), (["https://a/", "http://b/"], False), ("https://a/", False)):
            errors = provenance_errors([dict(source, signature={"suffix": ".asc", "signer": SIGNER, "key_sources": origins})], {})
            self.assertEqual(errors, [] if valid else ["image r: key_sources needs two https addresses"], origins)

    def test_a_version_set_aside_carries_its_reason(self):
        source = dict(BARE_SOURCE, base="https://h/", sums="S")
        for skipped, valid in (({"9.0": "beta only"}, True), ({"9.0": ""}, False), (["9.0"], False)):
            errors = provenance_errors([dict(source, skipped=skipped)], {})
            self.assertEqual(errors, [] if valid else ["image r: skipped needs a reason for each version"], skipped)

    def test_the_published_sources_name_where_their_hashes_come_from(self):
        sites = json.loads((ROOT / "sources/hash-sites.json").read_text())
        self.assertEqual(provenance_errors(image_sources(ROOT), sites), [])


if __name__ == "__main__":
    unittest.main()
