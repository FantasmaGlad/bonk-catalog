#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import contextlib
import http.client
import os
import socketserver
import threading
import unittest
import urllib.request
from unittest import mock

from catalog import build, hashes, network
from fixtures import SOURCE


class Served(socketserver.ThreadingTCPServer):
    daemon_threads = True


class Answer(socketserver.StreamRequestHandler):
    def handle(self):
        lines = []
        while (line := self.rfile.readline()) not in (b"\r\n", b"\n", b""):
            lines.append(line.decode("latin-1").rstrip("\r\n"))
        path = lines[0].split()[1]
        self.server.seen.append((path, dict(line.split(": ", 1) for line in lines[1:])))
        answer = self.server.answers[path]
        with contextlib.suppress(OSError):
            answer(self.wfile) if callable(answer) else self.wfile.write(answer)


def plain_to(port):
    class PlainConnection(http.client.HTTPConnection):
        def __init__(self, host, context=None, check_hostname=None, **options):
            http.client.HTTPConnection(host).host.encode("idna")
            super().__init__("127.0.0.1", port, **options)

    return PlainConnection


def ok(body):
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body


def moved(location):
    return f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 0\r\n\r\n".encode()


BAD_STATUS = b"NOT-HTTP garbage\r\n\r\n"
STRANGE_LOCATIONS = ("https://[", f"https://{'a' * 64}.test/", "https://h.test:port/")


class LocalServer(unittest.TestCase):
    def setUp(self):
        self.server = Served(("127.0.0.1", 0), Answer)
        self.server.answers, self.server.seen = {}, []
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        for patch in (mock.patch.object(http.client, "HTTPSConnection", plain_to(self.port)),
                      mock.patch.object(urllib.request, "getproxies", return_value={})):
            patch.start()
            self.addCleanup(patch.stop)

    def serve(self, **answers):
        self.server.answers.update({"/" + path: answer for path, answer in answers.items()})


class Reading(LocalServer):
    def test_a_malformed_status_line_is_a_network_error(self):
        self.serve(page=BAD_STATUS)
        with self.assertRaisesRegex(ConnectionError, r"https://h\.test/page: malformed HTTP response \(BadStatusLine\)"):
            network.fetch_text("https://h.test/page")

    def test_a_chunked_body_cut_short_is_a_network_error(self):
        self.serve(page=b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n10\r\nshort")
        with self.assertRaisesRegex(ConnectionError, r"malformed HTTP response \(IncompleteRead\)"):
            network.fetch_text("https://h.test/page")

    def test_a_redirect_out_of_https_is_refused_by_every_read(self):
        self.serve(page=moved(f"http://127.0.0.1:{self.port}/plain"), plain=ok(b"listing"))
        for read in (network.fetch_text, network.reachable, network.head, hashes.hash_url):
            with self.subTest(read=read.__name__):
                with self.assertRaisesRegex(network.SourceError, r"https://h\.test/page: redirected out of https"):
                    read("https://h.test/page")

    def test_a_redirect_through_plain_http_is_refused_before_it_is_followed(self):
        hop = f"http://127.0.0.1:{self.port}/hop"
        self.serve(page=moved(hop), hop=moved("https://h.test/final"), final=ok(b"listing"))
        with self.assertRaisesRegex(network.SourceError, f"redirected out of https to {hop}"):
            network.fetch_text("https://h.test/page")
        self.assertEqual([path for path, _ in self.server.seen], ["/page"])

    def test_a_plain_http_address_is_refused(self):
        self.serve(page=ok(b"listing"))
        with self.assertRaisesRegex(network.SourceError, rf"http://127\.0\.0\.1:{self.port}/page: not https"):
            network.fetch_text(f"http://127.0.0.1:{self.port}/page")
        self.assertEqual(self.server.seen, [])

    def test_a_body_cut_before_its_announced_length_is_a_network_error(self):
        self.serve(page=b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nonly ten b")
        with self.assertRaisesRegex(ConnectionError, r"https://h\.test/page: download cut, 90 announced bytes missing"):
            network.fetch_text("https://h.test/page")

    def test_an_unreadable_length_is_read_to_the_end(self):
        for length in (b"abc", b"4x", b"10, 10", b"-5"):
            self.serve(page=b"HTTP/1.1 200 OK\r\nContent-Length: " + length + b"\r\nConnection: close\r\n\r\nwhole")
            self.assertEqual(network.fetch_text("https://h.test/page"), "whole", length)

    def test_a_chunked_body_with_a_stray_length_is_read_whole(self):
        self.serve(page=b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 3\r\n\r\n5\r\nwhole\r\n0\r\n\r\n")
        self.assertEqual(network.fetch_text("https://h.test/page"), "whole")

    def test_an_invalid_address_is_a_source_error(self):
        with self.assertRaisesRegex(network.SourceError, r"https://h\.test/a b: invalid address"):
            network.fetch_text("https://h.test/a b")
        self.assertEqual(self.server.seen, [])

    def test_a_redirect_that_leads_nowhere_is_a_source_error(self):
        for location in STRANGE_LOCATIONS:
            self.serve(page=moved(location))
            with self.subTest(location), self.assertRaisesRegex(network.SourceError, r"https://h\.test/page: invalid address"):
                network.fetch_text("https://h.test/page")

    def test_a_document_in_place_of_a_file_has_no_size(self):
        for kind in ("application/xhtml+xml", "application/json", "application/problem+json; charset=utf-8", "text/xml"):
            self.serve(iso=f"HTTP/1.1 200 OK\r\nContent-Type: {kind}\r\nContent-Length: 9\r\nLast-Modified: Thu, 17 Sep 2026 10:00:00 GMT\r\n\r\n".encode())
            with self.subTest(kind), self.assertRaisesRegex(network.SourceError, "a web page instead of a file"):
                network.head("https://h.test/iso")

    def test_an_announced_length_that_is_not_a_file_size_is_refused(self):
        for length in (b"\xb2", b"-5", b"0", b"9" * 30, b""):
            self.serve(iso=b"HTTP/1.1 200 OK\r\nContent-Length: " + length + b"\r\nLast-Modified: Thu, 17 Sep 2026 10:00:00 GMT\r\n\r\n")
            with self.subTest(length), self.assertRaisesRegex(network.SourceError, "https://h.test/iso: no size"):
                network.head("https://h.test/iso")

    def test_a_text_larger_than_the_limit_is_refused(self):
        self.serve(page=ok(b"x" * (network.TEXT_LIMIT + 1)))
        with self.assertRaisesRegex(network.SourceError, rf"https://h\.test/page: larger than {network.TEXT_LIMIT} bytes"):
            network.fetch_text("https://h.test/page")

    def test_a_text_at_the_limit_is_read_whole(self):
        self.serve(page=ok(b"x" * network.TEXT_LIMIT))
        self.assertEqual(len(network.fetch_text("https://h.test/page")), network.TEXT_LIMIT)

    def test_a_read_without_limit_is_read_whole(self):
        self.serve(archive=ok(b"x" * (network.TEXT_LIMIT + 1)))
        self.assertEqual(len(network.fetch_bytes("https://h.test/archive", None)), network.TEXT_LIMIT + 1)

    def test_a_web_page_in_place_of_a_file_has_no_size(self):
        self.serve(iso=b"HTTP/1.1 200 OK\r\nContent-Type: Text/HTML\r\nContent-Length: 9\r\nLast-Modified: Thu, 17 Sep 2026 10:00:00 GMT\r\n\r\n")
        with self.assertRaisesRegex(network.SourceError, r"https://h\.test/iso: a web page instead of a file"):
            network.head("https://h.test/iso")

    def test_the_github_token_is_not_sent_to_the_redirect_target(self):
        self.serve(**{"repos/o/r/releases/latest": moved("https://objects.example.test/asset"), "asset": ok(b"{}")})
        with mock.patch.dict(os.environ, {"GH_TOKEN": "test-token"}):
            self.assertEqual(network.fetch_bytes("https://api.github.com/repos/o/r/releases/latest"), b"{}")
        (first, asked), (second, followed) = self.server.seen
        self.assertEqual((first, asked.get("Authorization")), ("/repos/o/r/releases/latest", "Bearer test-token"))
        self.assertEqual((second, followed["Host"]), ("/asset", "objects.example.test"))
        self.assertNotIn("Authorization", followed)

    def test_the_github_token_follows_a_redirect_within_the_github_api(self):
        self.serve(**{"repos/o/r/releases/latest": moved("https://api.github.com/repositories/1/releases/latest"),
                      "repositories/1/releases/latest": ok(b"{}")})
        with mock.patch.dict(os.environ, {"GH_TOKEN": "test-token"}):
            self.assertEqual(network.fetch_bytes("https://api.github.com/repos/o/r/releases/latest"), b"{}")
        self.assertEqual([headers.get("Authorization") for _, headers in self.server.seen], ["Bearer test-token"] * 2)


class Publication(LocalServer):
    def setUp(self):
        super().setUp()
        pause = mock.patch.object(build, "RETRY_PAUSE", 0)
        pause.start()
        self.addCleanup(pause.stop)

    def test_a_source_with_a_malformed_answer_does_not_stop_the_others(self):
        self.serve(bad=BAD_STATUS, good=ok(b"https://good.test/a.iso"))
        sources = [dict(SOURCE, id="a", page="https://h.test/bad"), dict(SOURCE, id="b", page="https://h.test/good")]
        resolve = lambda source, fetch, **_: {"id": source["id"], "url": fetch(source["page"])}
        with mock.patch.object(build, "resolve", side_effect=resolve):
            catalog, failures = build.build(sources, [], {}, {}, 100)
        self.assertEqual([(image["id"], image["url"]) for image in catalog["images"]], [("b", "https://good.test/a.iso")])
        self.assertEqual([failure["id"] for failure in failures], ["a"])
        self.assertIn("malformed HTTP response", failures[0]["error"])
        self.assertEqual([path for path, _ in self.server.seen].count("/bad"), 2)

    def test_a_previous_catalog_with_a_malformed_answer_is_read_again(self):
        self.serve(catalog=BAD_STATUS)
        self.assertIsNone(build.previous_catalog(["https://c.test/catalog"], []))
        self.assertEqual(len(self.server.seen), 2)

    def test_a_source_with_an_invalid_address_fails_at_once(self):
        resolve = lambda source, fetch, **_: {"id": source["id"], "url": fetch("https://h.test/a b")}
        with mock.patch.object(build, "resolve", side_effect=resolve), mock.patch.object(build.time, "sleep") as sleep:
            catalog, failures = build.build([SOURCE], [], {}, {}, 100)
        self.assertEqual(catalog["images"], [])
        self.assertIn("invalid address", failures[0]["error"])
        sleep.assert_not_called()

    def test_a_previous_catalog_redirected_out_of_https_is_not_trusted(self):
        self.serve(**{"catalog": moved(f"http://127.0.0.1:{self.port}/plain"), "plain": ok(b"{}"), "catalog.sig": ok(b"s")})
        with mock.patch.object(build, "signed", return_value=True):
            self.assertIsNone(build.previous_catalog(["https://c.test/catalog"], []))


if __name__ == "__main__":
    unittest.main()
