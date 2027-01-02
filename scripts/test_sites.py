#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import hashlib
import unittest

from catalog import hashes, network, sites
from test_network import LocalServer, moved, ok


class Sites(unittest.TestCase):
    def test_hosts_of_one_domain_are_one_site(self):
        for asked, served in (
            ("https://download.example.org/a", "https://cdn7.example.org/a"),
            ("https://downloads.sourceforge.net/p/a", "https://netix.dl.sourceforge.net/p/a"),
            ("https://github.com/o/r/releases/download/1/a", "https://release-assets.githubusercontent.com/a"),
        ):
            self.assertTrue(sites.same_site(asked, served), served)

    def test_a_mirror_is_another_site(self):
        for asked, served in (
            ("https://files.kde.org/a", "https://mirrors.ircam.fr/a"),
            ("https://mirror.example.co.uk/a", "https://evil.co.uk/a"),
            ("https://one.github.io/a", "https://two.github.io/a"),
            ("https://example.org/a", "https://example.org.evil.net/a"),
        ):
            self.assertFalse(sites.same_site(asked, served), served)


class UnsignedReads(LocalServer):
    def test_a_text_served_by_another_site_is_refused(self):
        self.serve(sums=moved("https://mirror.other.net/copy"), copy=ok(b"0  a.iso"))
        with self.assertRaisesRegex(network.SourceError, r"https://h\.test/sums: answered by https://mirror\.other\.net/copy"):
            network.fetch_text("https://h.test/sums")

    def test_a_text_served_by_another_host_of_the_site_is_read(self):
        self.serve(sums=moved("https://cdn.h.test/copy"), copy=ok(b"0  a.iso"))
        self.assertEqual(network.fetch_text("https://h.test/sums"), "0  a.iso")

    def test_bytes_whose_signature_is_checked_may_come_from_a_mirror(self):
        self.serve(sums=moved("https://mirror.other.net/copy"), copy=ok(b"0  a.iso"))
        self.assertEqual(network.fetch_bytes("https://h.test/sums"), b"0  a.iso")

    def test_a_hash_is_computed_from_a_mirror_only_against_the_publisher_hash(self):
        self.serve(iso=moved("https://mirror.other.net/copy"), copy=ok(b"data"))
        with self.assertRaisesRegex(network.SourceError, "answered by"):
            hashes.hash_url("https://h.test/iso")
        sha256 = hashlib.sha256(b"data").hexdigest()
        self.assertEqual(hashes.hash_url("https://h.test/iso", "sha256", sha256), sha256)


if __name__ == "__main__":
    unittest.main()
