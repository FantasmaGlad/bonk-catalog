#!/usr/bin/env python3
import unittest

from catalog import hashes, network
from fixtures import HASH_A, HASH_B


class Parsing(unittest.TestCase):
    def test_both_hash_formats(self):
        text = f"{HASH_A} *a.iso\n{HASH_B}  b.iso\nSHA256 (c.iso) = {HASH_A}\n# comment\n"
        self.assertEqual(
            hashes.parse_sums(text), {"a.iso": HASH_A, "b.iso": HASH_B, "c.iso": HASH_A}
        )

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


if __name__ == "__main__":
    unittest.main()
