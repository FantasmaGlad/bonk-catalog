#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import unittest
from unittest import mock

from catalog import hashes, network
from fixtures import HASH_A, HASH_B


class Parsing(unittest.TestCase):
    def test_both_hash_formats(self):
        text = f"{HASH_A} *a.iso\n{HASH_B}  b.iso\nSHA256 (c.iso) = {HASH_A}\n# comment\n"
        self.assertEqual(
            hashes.parse_sums(text), {"a.iso": HASH_A, "b.iso": HASH_B, "c.iso": HASH_A}
        )

    def test_a_sha256_is_kept_when_the_same_file_lists_a_sha512(self):
        for text in (f"{HASH_A}  a.iso\n{'c' * 128}  a.iso\n", f"{'c' * 128}  a.iso\n{HASH_A}  a.iso\n"):
            self.assertEqual(hashes.parse_sums(text), {"a.iso": HASH_A})

    def test_highest_version_is_numeric_not_textual(self):
        listed = {"x-9.iso": HASH_A, "x-10.iso": HASH_B, "other.iso": HASH_A}
        self.assertEqual(hashes.pick_file(listed, r"x-(\d+)\.iso"), ("x-10.iso", "10", HASH_B))

    def test_no_match_is_an_error(self):
        with self.assertRaises(network.SourceError):
            hashes.pick_file({"a.iso": HASH_A}, r"b-(\d+)\.iso")


class ListingOrder(unittest.TestCase):
    def test_the_newest_hash_file_is_chosen_by_number(self):
        listing = "F-9-CHECKSUM F-10-CHECKSUM F-10-CHECKSUM"
        self.assertEqual(hashes.find_in_listing(listing, r"F-\d+-CHECKSUM"), "F-10-CHECKSUM")

    def test_a_listing_without_hash_file_is_refused(self):
        with self.assertRaisesRegex(network.SourceError, "no hash file matches"):
            hashes.find_in_listing("nothing", r"F-\d+-CHECKSUM")

class HashUrl(unittest.TestCase):
    @staticmethod
    def served(final_url, missing=0):
        body = mock.MagicMock()
        body.__enter__.return_value = body
        body.geturl.return_value = final_url
        body.length = missing
        body.headers = {}
        body.read.side_effect = [b"data", b""]
        return mock.patch.object(network.urllib.request.OpenerDirector, "open", return_value=body)

    def test_a_file_is_hashed_and_checked_against_the_publisher_hash(self):
        sha1 = "a17c9aaa61e80a1bf71d0d850af4e5baa9800bbd"
        sha256 = "3a6eb0790f39ac87c94f3856b2dd2c5d110e6811602261a9a923d3bb23adc8b7"
        with self.served("https://h/a.iso"):
            self.assertEqual(hashes.hash_url("https://h/a.iso", "sha1", sha1), sha256)

    def test_a_wrong_publisher_hash_refuses_the_file(self):
        with self.served("https://h/a.iso"):
            with self.assertRaisesRegex(network.SourceError, "does not match"):
                hashes.hash_url("https://h/a.iso", "sha1", "0" * 40)

    def test_a_download_cut_short_is_a_network_error_not_a_wrong_hash(self):
        with self.served("https://h/a.iso", missing=1396197372):
            with self.assertRaisesRegex(ConnectionError, "cut, 1396197372 announced bytes missing"):
                hashes.hash_url("https://h/a.iso", "sha1", "0" * 40)

    def test_a_download_past_its_deadline_is_a_network_error(self):
        with self.served("https://h/a.iso"), mock.patch.object(
            hashes.time, "monotonic", side_effect=[0, hashes.DOWNLOAD_SECONDS + 1]
        ):
            with self.assertRaisesRegex(ConnectionError, "still downloading after 60 minutes"):
                hashes.hash_url("https://h/a.iso")

    def test_a_download_without_length_is_hashed_as_served(self):
        with self.served("https://h/a.iso", missing=None):
            self.assertEqual(len(hashes.hash_url("https://h/a.iso")), 64)

    def test_a_file_out_of_https_is_not_hashed(self):
        with self.served("http://mirror/a.iso") as opened:
            with self.assertRaisesRegex(network.SourceError, "not https"):
                hashes.hash_url("http://mirror/a.iso")
        opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
