#!/usr/bin/env python3
import unittest

from bonk_sources import pem_of, trusted_keys

CURRENT = "0aa9f466763f33450ae82117f300d4903262a84a2111ae313df1e8b15ab167d4"
# Known-good PEM of CURRENT that the catalog signature check accepts, pinning the encoding.
CURRENT_PEM = "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEACqn0ZnY/M0UK6CEX8wDUkDJiqEohEa4xPfHosVqxZ9Q=\n-----END PUBLIC KEY-----\n"


class BonkSources(unittest.TestCase):
    def test_a_trusted_key_gives_the_pem_openssl_reads(self):
        self.assertEqual(pem_of(CURRENT), CURRENT_PEM)

    def test_trusted_keys_file(self):
        cases = [
            (f"{CURRENT}\n{'e' * 64}\n", [CURRENT, "e" * 64]),
            (f"\n{CURRENT}\n\n", [CURRENT]),
            ("", None),
            (CURRENT.upper(), None),
            (CURRENT[:-1], None),
            (f"{CURRENT} current", None),
        ]
        for text, expected in cases:
            if expected is None:
                with self.assertRaises(ValueError, msg=text):
                    trusted_keys(text)
            else:
                self.assertEqual(trusted_keys(text), expected)


if __name__ == "__main__":
    unittest.main()
