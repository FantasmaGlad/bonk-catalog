#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import unittest

from catalog.limits import ComputeBudget, Deferred, HostSlots, source_host


class Hosts(unittest.TestCase):
    def test_the_host_comes_from_the_address_a_source_reads_first(self):
        cases = [
            ({"base": "https://cdimage.debian.org/debian-cd/"}, "cdimage.debian.org"),
            ({"page": "https://api.github.com/repos/a/b/releases"}, "api.github.com"),
            ({"latest": "https://example.org/latest"}, "example.org"),
            ({"folders": "https://dlc.openindiana.org/isos/"}, "dlc.openindiana.org"),
            ({"fwlink": "2289031", "version": "11"}, "go.microsoft.com"),
            ({"official_page": "https://vendor.example/download"}, "vendor.example"),
            ({"id": "nothing"}, ""),
        ]
        for source, host in cases:
            with self.subTest(host=host):
                self.assertEqual(source_host(source), host)

    def test_sources_of_one_host_share_a_slot(self):
        slots = HostSlots(2)
        debian = slots({"base": "https://cdimage.debian.org/a/"})
        self.assertIs(debian, slots({"base": "https://cdimage.debian.org/b/"}))
        self.assertIsNot(debian, slots({"base": "https://download.fedoraproject.org/"}))


class Budget(unittest.TestCase):
    def test_whole_downloads_stop_at_the_limit(self):
        calls = []
        budget = ComputeBudget(lambda url, *args: calls.append((url, args)) or "a" * 64, 2)
        self.assertEqual(budget("https://a/1.iso"), "a" * 64)
        self.assertEqual(budget("https://a/2.iso", "sha512", "e" * 128), "a" * 64)
        with self.assertRaises(Deferred):
            budget("https://a/3.iso")
        self.assertEqual(calls, [("https://a/1.iso", ()), ("https://a/2.iso", ("sha512", "e" * 128))])


if __name__ == "__main__":
    unittest.main()
