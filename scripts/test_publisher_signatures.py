#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import unittest
from pathlib import Path
from unittest import mock

from catalog import network, sources
from catalog.image_sources import image_sources
from fixtures import BARE_SOURCE, HASH_A, HASH_B, SOURCE


class Signed(unittest.TestCase):
    SOURCE = dict(SOURCE, signature={"suffix": ".gpg", "signer": "F" * 40})
    SUMS = f"{HASH_A} *ubuntu-26.04.1-desktop-amd64.iso\n".encode()

    def resolve(self, verify):
        raw = {"https://example.org/26.04/SHA256SUMS": self.SUMS, "https://example.org/26.04/SHA256SUMS.gpg": b"sig"}
        return sources.resolve(
            self.SOURCE, fetch=None, stat=lambda _: (5, "2026-08-01"), fetch_raw=raw.__getitem__, verify=verify
        )

    def test_the_hash_file_is_read_only_after_its_signature(self):
        seen = []
        image = self.resolve(lambda data, signature, signer: seen.append((data, signature, signer)) or data)
        self.assertEqual(seen, [(self.SUMS, b"sig", "F" * 40)])
        self.assertEqual(image["sha256"], HASH_A)

    def test_a_bad_signature_refuses_the_source(self):
        def refuse(*_):
            raise network.SourceError("hash file not signed")

        with self.assertRaises(network.SourceError):
            self.resolve(refuse)

    def test_a_pinned_key_exists_for_every_signer(self):
        sources = image_sources(Path(__file__).resolve().parents[1])
        keys = Path(__file__).resolve().parents[1] / "keys/publishers"
        for signer in {s["signature"]["signer"] for s in sources if "signer" in s.get("signature", {})}:
            self.assertTrue((keys / f"{signer}.asc").is_file(), signer)
        for source in sources:
            if source.get("signature", {}).get("signer_from") == "fedora":
                self.assertIn(f"/{source['signature']['release']}/", source["base"], source["id"])


class SignedElsewhere(unittest.TestCase):
    def test_a_clearsigned_hash_file_is_read_from_its_signed_part(self):
        source = dict(SOURCE, signature={"clearsigned": True, "signer": "F" * 40})
        raw = {"https://example.org/26.04/SHA256SUMS": b"signed"}
        seen = []

        def verify(data, signature, signer):
            seen.append((data, signature, signer))
            return f"{HASH_A} *ubuntu-26.04.1-desktop-amd64.iso\n".encode()

        image = sources.resolve(source, fetch=None, stat=lambda _: (5, "2026-08-01"), fetch_raw=raw.__getitem__, verify=verify)
        self.assertEqual(seen, [(b"signed", None, "F" * 40)])
        self.assertEqual(image["sha256"], HASH_A)

    def test_a_signed_copy_on_another_site_replaces_the_mirror_file(self):
        copy = "https://www.example.org/26.04/CHECKSUM.asc"
        source = dict(SOURCE, signature={"clearsigned": copy, "signer": "F" * 40})
        raw = {copy: b"signed copy"}
        verify = lambda data, signature, signer: f"SHA256 (ubuntu-26.04.1-desktop-amd64.iso) = {HASH_A}".encode()
        image = sources.resolve(source, fetch=None, stat=lambda _: (5, "2026-08-01"), fetch_raw=raw.__getitem__, verify=verify)
        self.assertEqual(image["sha256"], HASH_A)

    def test_a_hash_file_next_to_the_image_is_signed_too(self):
        source = {
            **BARE_SOURCE,
            "latest": "https://l/leap.iso",
            "pattern": "(?P<url>https://\\S+\\.iso)",
            "verify_suffix": ".sha512",
            "version": "1",
            "signature": {"suffix": ".asc", "signer": "F" * 40},
        }
        raw = {"https://l/leap-1.iso.sha512": b"sums", "https://l/leap-1.iso.sha512.asc": b"sig"}
        seen = []

        def verify(data, signature, signer):
            seen.append((data, signature))
            return f"{'c' * 128}  leap-1.iso".encode()

        with mock.patch.object(sources, "request") as request:
            request.return_value.__enter__.return_value.geturl.return_value = "https://l/leap-1.iso"
            image = sources.resolve(
                source, fetch=None, stat=lambda _: (5, "2026-01-02"), fetch_raw=raw.__getitem__, verify=verify,
                compute=lambda url, algorithm, expected: HASH_B if expected == "c" * 128 else self.fail(expected),
            )
        self.assertEqual(seen, [(b"sums", b"sig")])
        self.assertEqual(image["sha256"], HASH_B)


if __name__ == "__main__":
    unittest.main()
