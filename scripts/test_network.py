#!/usr/bin/env python3
import http.client
import os
import socketserver
import threading
import unittest
import urllib.request
from unittest import mock

from catalog import build, network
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
        self.wfile.write(self.server.answers[path])


class PlainTcpForHttps(urllib.request.HTTPSHandler):
    def __init__(self, port):
        super().__init__()
        self.port = port

    def https_open(self, req):
        return self.do_open(self.connect, req)

    def connect(self, host, **options):
        return http.client.HTTPConnection("127.0.0.1", self.port, **options)


def ok(body):
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body


def moved(location):
    return f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 0\r\n\r\n".encode()


BAD_STATUS = b"NOT-HTTP garbage\r\n\r\n"


class LocalServer(unittest.TestCase):
    def setUp(self):
        self.server = Served(("127.0.0.1", 0), Answer)
        self.server.answers, self.server.seen = {}, []
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), PlainTcpForHttps(self.port))
        urllib.request.install_opener(opener)
        self.addCleanup(urllib.request.install_opener, None)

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

    def test_a_redirect_out_of_https_is_refused(self):
        self.serve(page=moved(f"http://127.0.0.1:{self.port}/plain"), plain=ok(b"listing"))
        with self.assertRaisesRegex(network.SourceError, r"https://h\.test/page: redirected out of https"):
            network.fetch_text("https://h.test/page")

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

    def test_the_github_token_is_not_sent_to_the_redirect_target(self):
        self.serve(**{"repos/o/r/releases/latest": moved("https://objects.example.test/asset"), "asset": ok(b"{}")})
        with mock.patch.dict(os.environ, {"GH_TOKEN": "test-token"}):
            self.assertEqual(network.fetch_bytes("https://api.github.com/repos/o/r/releases/latest"), b"{}")
        (first, asked), (second, followed) = self.server.seen
        self.assertEqual((first, asked.get("Authorization")), ("/repos/o/r/releases/latest", "Bearer test-token"))
        self.assertEqual((second, followed["Host"]), ("/asset", "objects.example.test"))
        self.assertNotIn("Authorization", followed)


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

    def test_a_previous_catalog_redirected_out_of_https_is_not_trusted(self):
        self.serve(**{"catalog": moved(f"http://127.0.0.1:{self.port}/plain"), "plain": ok(b"{}"), "catalog.sig": ok(b"s")})
        with mock.patch.object(build, "signed", return_value=True):
            self.assertIsNone(build.previous_catalog(["https://c.test/catalog"], []))


if __name__ == "__main__":
    unittest.main()
