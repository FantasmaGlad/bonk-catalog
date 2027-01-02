#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import unittest
from unittest import mock

from catalog import network, sources
from fixtures import HASH_A, HASH_B, SOURCE


class Windows(unittest.TestCase):
    SOURCE = {
        "id": "w",
        "family": "windows",
        "name": "Windows",
        "channel": "lts",
        "arch": "x86_64",
        "homepage": "https://h/",
        "version": "11",
        "fwlink": 1,
        "note": "evaluation",
    }

    def response(self, url):
        answer = mock.MagicMock()
        answer.__enter__.return_value = answer
        answer.geturl.return_value = url
        answer.headers = {"Content-Length": "5", "Last-Modified": "Thu, 17 Sep 2026 10:00:00 GMT"}
        return answer

    def test_hash_computed_once_then_kept(self):
        url = "https://software-static.download.prss.microsoft.com/x/w.iso"
        with mock.patch.object(sources, "request", return_value=self.response(url)):
            first = sources.resolve(self.SOURCE, compute=lambda _: HASH_A)
            kept = sources.resolve(
                self.SOURCE,
                previous={"url": url, "size_bytes": 5, "sha256": HASH_B},
                compute=lambda _: self.fail("must not download again"),
            )
        self.assertEqual((first["sha256"], kept["sha256"]), (HASH_A, HASH_B))
        self.assertEqual(first["note"], "evaluation")

    def test_a_changed_size_computes_the_hash_again(self):
        url = "https://software-static.download.prss.microsoft.com/x/w.iso"
        with mock.patch.object(sources, "request", return_value=self.response(url)):
            image = sources.resolve(
                self.SOURCE, previous={"url": url, "size_bytes": 4, "sha256": HASH_B}, compute=lambda _: HASH_A
            )
        self.assertEqual(image["sha256"], HASH_A)

    def test_a_direct_address_is_hashed_and_dated(self):
        source = {key: value for key, value in self.SOURCE.items() if key != "fwlink"} | {"direct": "https://t/T.ISO"}
        with mock.patch.object(sources, "request", return_value=self.response("https://t/T.ISO")):
            image = sources.resolve(source, compute=lambda _: HASH_A)
        self.assertEqual(
            (image["url"], image["sha256"], image["size_bytes"], image["released"]),
            ("https://t/T.ISO", HASH_A, 5, "2026-09-17"),
        )

    def test_a_direct_address_leading_out_of_iso_is_refused(self):
        source = {key: value for key, value in self.SOURCE.items() if key != "fwlink"} | {"direct": "https://t/T.ISO"}
        with mock.patch.object(sources, "request", return_value=self.response("https://t/T.zip")):
            with self.assertRaisesRegex(network.SourceError, "leads to"):
                sources.resolve(source, compute=lambda _: HASH_A)

    def test_a_direct_address_answered_by_another_site_is_refused(self):
        source = {key: value for key, value in self.SOURCE.items() if key != "fwlink"} | {"direct": "https://t.test/T.ISO"}
        with mock.patch.object(sources, "request", return_value=self.response("https://other.net/T.ISO")):
            with self.assertRaisesRegex(network.SourceError, "https://t.test/T.ISO: leads to https://other.net/T.ISO"):
                sources.resolve(source, compute=lambda _: HASH_A)
        with mock.patch.object(sources, "request", return_value=self.response("https://cdn.t.test/T.ISO")):
            self.assertEqual(sources.resolve(source, compute=lambda _: HASH_A)["url"], "https://cdn.t.test/T.ISO")

    def test_a_direct_address_out_of_https_is_refused_without_connection(self):
        source = {key: value for key, value in self.SOURCE.items() if key != "fwlink"} | {"direct": "http://t/T.ISO"}
        with mock.patch.object(network.urllib.request.OpenerDirector, "open") as opened:
            with self.assertRaisesRegex(network.SourceError, "http://t/T.ISO: not https"):
                sources.resolve(source, compute=lambda _: HASH_A)
        opened.assert_not_called()

    def test_a_file_without_size_or_date_is_refused(self):
        answer = self.response("https://software-static.download.prss.microsoft.com/x/w.iso")
        answer.headers = {"Content-Length": "5"}
        with mock.patch.object(sources, "request", return_value=answer):
            with self.assertRaisesRegex(network.SourceError, "no size or date"):
                sources.resolve(self.SOURCE, compute=lambda _: HASH_A)

    def test_a_link_leaving_microsoft_is_refused(self):
        for final in (
            "https://evil.example/w.iso",
            "https://evil.example/.microsoft.com/w.iso",
            "https://evil.example/x?u=.microsoft.com/w.iso",
            "https://microsoft.com.evil.example/w.iso",
        ):
            with mock.patch.object(sources, "request", return_value=self.response(final)):
                with self.assertRaisesRegex(network.SourceError, "leads to"):
                    sources.resolve(self.SOURCE, compute=lambda _: HASH_A)


if __name__ == "__main__":
    unittest.main()
