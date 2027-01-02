#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import check_published
from catalog import network


def catalog(sequence):
    return json.dumps({"sequence": sequence}).encode()


class Served(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.work.cleanup)
        folder = Path(cls.work.name)
        cls.key, cls.public = folder / "key.pem", folder / "key-0.pub.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", cls.key], check=True)
        subprocess.run(["openssl", "pkey", "-in", cls.key, "-pubout", "-out", cls.public], check=True)

    def signature(self, manifest):
        source, out = Path(self.work.name, "m"), Path(self.work.name, "s")
        source.write_bytes(manifest)
        subprocess.run(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", self.key, "-in", source, "-out", out], check=True)
        return out.read_bytes()

    def check(self, manifests, signatures, built=2):
        answers = {"https://c/catalog.json": list(manifests), "https://c/catalog.json.sig": list(signatures)}
        clock = iter(range(0, 10**6, check_published.PAUSE))

        def fetch(url):
            answer = answers[url].pop(0) if len(answers[url]) > 1 else answers[url][0]
            if isinstance(answer, Exception):
                raise answer
            return answer

        expected = catalog(built), self.signature(catalog(built))
        with mock.patch.object(check_published, "fetch_bytes", side_effect=fetch), \
                mock.patch.object(check_published.time, "sleep"), \
                mock.patch.object(check_published.time, "monotonic", side_effect=lambda: next(clock)):
            return check_published.published_error("https://c/catalog.json", expected, [self.public])

    def test_the_publication_is_checked_once_both_files_are_served(self):
        old, new = catalog(1), catalog(2)
        for manifests, signatures in (
            ([new], [self.signature(new)]),
            ([old, old, new], [self.signature(old), self.signature(new)]),
            ([new], [self.signature(old), self.signature(old), self.signature(new)]),
            ([OSError("reset"), new], [network.SourceError("x"), self.signature(new)]),
        ):
            self.assertIsNone(self.check(manifests, signatures))

    def test_a_publication_never_served_fails_after_the_deadline(self):
        old, new = catalog(1), catalog(2)
        self.assertIn("catalog.json still serves sequence 1 instead of 2", self.check([old], [self.signature(new)]))
        self.assertIn("catalog.json.sig is not the signature published", self.check([new], [self.signature(old)]))
        self.assertIn("down", self.check([OSError("down")], [self.signature(new)]))

    def test_another_content_under_the_same_sequence_fails_at_once(self):
        forged = json.dumps({"sequence": 2, "images": []}).encode()
        self.assertIn("catalog.json differs from the publication", self.check([forged, catalog(2)], [self.signature(catalog(2))]))

    def test_a_signature_no_trusted_key_made_fails(self):
        new = catalog(2)
        with mock.patch.object(self, "signature", return_value=b"0" * 64):
            self.assertIn("matches no key Bonk trusts", self.check([new], [b"0" * 64]))


if __name__ == "__main__":
    unittest.main()
