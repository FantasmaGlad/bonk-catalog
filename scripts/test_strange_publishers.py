#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import http.client
import socket
import time
import unittest
from unittest import mock

from catalog import build, deadlines, hashes, kept, limits, network, sources, watch
from fixtures import BARE_SOURCE, HASH_A, SOURCE
from test_network import STRANGE_LOCATIONS, LocalServer, moved, ok

GOOD = dict(SOURCE, id="good", base="https://good.test/", sums="good")
SUMS = ok(f"{HASH_A}  ubuntu-26.04.1-desktop-amd64.iso\n".encode())
ISO = b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nLast-Modified: Thu, 17 Sep 2026 10:00:00 GMT\r\n\r\n"


def drip(start=b""):
    def answer(wfile):
        wfile.write(start)
        for _ in range(200):
            wfile.write(b"a")
            time.sleep(0.05)

    return answer


class Strange(LocalServer):
    def setUp(self):
        super().setUp()
        for module in (build, kept):
            patch = mock.patch.object(module, "RETRY_PAUSE", 0)
            patch.start()
            self.addCleanup(patch.stop)
        floor = mock.patch.object(kept, "SMALLEST_IMAGE", 1)
        floor.start()
        self.addCleanup(floor.stop)
        self.serve(**{"good": SUMS, "ubuntu-26.04.1-desktop-amd64.iso": ISO})

    def publish(self, strange, previous=()):
        catalog, failures = build.build([strange, GOOD], [], {}, {"images": list(previous)}, 100)
        images = {image["id"]: image["status"] for image in catalog["images"]}
        self.assertEqual(images.pop("good"), "online")
        return images, {failure["id"]: failure["error"] for failure in failures}


class OthersGoOn(Strange):
    OLD = {"id": SOURCE["id"], "version": "26.04.1", "url": "https://h.test/old.iso", "size_bytes": 5, "sha256": HASH_A, "checked": "1970-01-01"}

    def test_a_strange_redirect_of_a_kept_image_stops_nobody(self):
        for location in STRANGE_LOCATIONS:
            self.serve(SHA256SUMS=moved(location), **{"old.iso": moved(location)})
            with self.subTest(location):
                images, failures = self.publish(dict(SOURCE, base="https://h.test/"), [self.OLD])
                self.assertEqual(images, {SOURCE["id"]: "stale"})
                self.assertIn("invalid address", failures[SOURCE["id"]])

    def test_an_unforeseen_error_anywhere_in_a_source_stays_its_own(self):
        for module, step in ((build, "resolve"), (build, "changed_file"), (build, "lower_version"), (kept, "answered")):
            real = getattr(module, step)

            def odd(first, *rest, **options):
                if "h.test" in str(first) or "h.test" in str(rest[:1]):
                    raise KeyError("odd")
                return real(first, *rest, **options)

            self.serve(SHA256SUMS=ok(b"") if step == "answered" else SUMS)
            with self.subTest(step), mock.patch.object(module, step, side_effect=odd), mock.patch("traceback.print_exception"):
                images, failures = self.publish(dict(SOURCE, base="https://h.test/"), [self.OLD])
                self.assertEqual(images, {SOURCE["id"]: "stale"})
                self.assertIn("KeyError", failures[SOURCE["id"]])

    def test_a_value_bonk_cannot_read_stays_out_of_the_catalog(self):
        page = {"page": "https://h.test/page", "url_prefix": "https://h.test/", "pattern": r'"(?P<url>a\.iso)"(?: v(?P<version>[^"]*)")?,"size":(?P<size>\d+),(?P<sha256>\w+)'}
        self.serve(**{"a.iso": ISO})
        for text in (f'"a.iso","size":5,{HASH_A}', f'"a.iso" v","size":5,{HASH_A}', f'"a.iso" v1\x01","size":5,{HASH_A}',
                     f'"a.iso" v1","size":0,{HASH_A}', f'"a.iso" v1","size":{1 << 64},{HASH_A}'):
            self.serve(page=ok(text.encode()))
            with self.subTest(text):
                images, failures = self.publish({**BARE_SOURCE, **page})
                self.assertEqual((images, list(failures)), ({}, ["r"]))


class TotalTime(Strange):
    def timed(self, call):
        started = time.monotonic()
        answer = call()
        self.assertLess(time.monotonic() - started, 5)
        return answer

    def test_a_publisher_that_drips_its_answers_ends_with_its_own_time(self):
        for answer in (drip(), drip(b"HTTP/1.1 200 OK\r\nX: "), drip(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")):
            self.serve(slow=answer)
            strange = dict(SOURCE, base="https://h.test/", sums="slow")
            with mock.patch.object(build, "READ_SECONDS", 0.5):
                _, failures = self.timed(lambda: self.publish(strange))
            self.assertIn("time", failures[SOURCE["id"]])

    def test_the_sources_of_a_publisher_share_its_time_and_never_wait_once_it_is_over(self):
        self.serve(**{f"slow{n}": drip() for n in range(12)})
        slow = [dict(SOURCE, id=f"s{n}", base="https://h.test/", sums=f"slow{n}") for n in range(12)]
        with mock.patch.object(build, "READ_SECONDS", 0.5), mock.patch.object(build, "RETRY_PAUSE", 30):
            catalog, failures = self.timed(lambda: build.build([*slow, GOOD], [], {}, {}, 100))
        self.assertEqual([image["id"] for image in catalog["images"]], ["good"])
        self.assertEqual(len(failures), 12)
        self.assertLessEqual(sum(path.startswith("/slow") for path, _ in self.server.seen), 2 * build.PER_HOST)

    def test_a_name_with_many_silent_addresses_ends_with_the_time_of_its_publisher(self):
        listener = socket.create_server(("127.0.0.1", 0), backlog=0)
        self.addCleanup(listener.close)
        port, resolved = listener.getsockname()[1], socket.getaddrinfo
        self.addCleanup(socket.create_connection(("127.0.0.1", port)).close)
        silent = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))] * 8
        addresses = lambda host, *rest, **options: silent if host == "silent.test" else resolved(host, *rest, **options)
        with mock.patch.object(socket, "getaddrinfo", addresses), \
                mock.patch.object(http.client, "HTTPSConnection", http.client.HTTPConnection), \
                limits.HostTime(1)("silent.test"), self.assertRaises(OSError):
            started = time.monotonic()
            network.fetch_text("https://silent.test/")
        self.assertLess(time.monotonic() - started, 2)

    def test_an_address_that_refuses_leaves_the_next_one_to_answer(self):
        with socket.create_server(("127.0.0.1", 0)) as closed:
            refused = closed.getsockname()
        resolved = socket.getaddrinfo
        two = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)) for port in (refused[1], self.port)]
        addresses = lambda host, *rest, **options: two if host == "two.test" else resolved(host, *rest, **options)
        with mock.patch.object(socket, "getaddrinfo", addresses), \
                deadlines.first_answering(("two.test", 443), 5) as sock:
            self.assertEqual(sock.getpeername()[1], self.port)

    def test_a_download_has_its_own_time_and_leaves_the_time_to_read(self):
        budget = limits.ComputeBudget(lambda url: time.sleep(0.3) or network.fetch_text("https://h.test/good"), 8, seconds=1)
        reading = limits.HostTime(0.25)
        with reading("h.test"):
            budget("https://h.test/a.iso")
            network.fetch_text("https://h.test/good")
        self.assertLess(reading.spent["h.test"], 0.25)

    def test_a_dripping_download_ends(self):
        self.serve(iso=drip(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n"))
        budget = limits.ComputeBudget(hashes.hash_url, 8, seconds=0.5)
        with self.assertRaises(OSError):
            self.timed(lambda: budget("https://h.test/iso"))

    def test_one_publisher_never_takes_the_whole_budget_of_downloads(self):
        budget = limits.ComputeBudget(lambda url: "a" * 64, 8, per_host=2)
        budget("https://a.test/1"), budget("https://a.test/2")
        with self.assertRaises(limits.Deferred):
            budget("https://a.test/3")
        self.assertEqual(budget("https://b.test/1"), "a" * 64)

    def test_an_image_missing_from_the_catalog_is_computed_before_those_it_has(self):
        self.serve(**{"sums": ok(f"{'c' * 128}  a-1.iso\n".encode()), "a-1.iso": ISO, "old": ISO})
        images = [dict(SOURCE, id=f"i{n}", base=f"https://h{n}.test/", sums="sums", pattern=r"a-(\d+)\.iso") for n in range(6)]
        previous = {"images": [{"id": f"i{n}", "url": "https://h.test/old", "size_bytes": 5, "checked": "1970-01-01"} for n in range(4)]}
        with mock.patch.object(build, "COMPUTE_LIMIT", 3):
            catalog, _ = build.build(images, [], {}, previous, 100, compute=lambda *_: HASH_A)
        status = {image["id"]: image["status"] for image in catalog["images"]}
        self.assertEqual(list(status), [image["id"] for image in images])
        self.assertEqual((status["i4"], status["i5"]), ("online", "online"))
        self.assertEqual(sorted(status.values()), ["online"] * 3 + ["stale"] * 3)

    def test_a_publication_leaves_downloads_to_the_other_publishers(self):
        listed = dict(SOURCE, pattern=r"a-(\d+)\.iso")
        self.serve(**{"sums": ok(f"{'c' * 128}  a-1.iso\n".encode()), "a-1.iso": ISO})
        many = [dict(listed, id=f"m{n}", base="https://many.test/", sums="sums") for n in range(8)]
        one = dict(listed, id="one", base="https://one.test/", sums="sums")
        catalog, _ = build.build([*many, one], [], {}, {}, 100, compute=lambda *_: HASH_A)
        self.assertEqual(sum(image["id"] != "one" for image in catalog["images"]), build.COMPUTE_PER_HOST)
        self.assertIn("one", [image["id"] for image in catalog["images"]])


class Watch(Strange):
    def releases(self, fetch, probe=None):
        strange = dict(SOURCE, base="https://h.test/26.04/")
        good = dict(SOURCE, family="good", base="https://good.test/26.04/")
        return watch.newer_releases([strange, good], [], fetch, probe or (lambda source: {"version": "x", "url": source["base"]}))

    def test_an_unforeseen_error_leaves_the_news_of_the_others(self):
        def fetch(url):
            if "h.test" in url:
                raise KeyError("odd")
            return '<a href="27.04/">'

        self.assertEqual([found["family"] for found in self.releases(fetch)], ["good"])

    def test_an_unforeseen_candidate_leaves_the_news_of_the_others(self):
        probe = lambda source: {"version": "x", "url": source["base"]} if "good" in source["base"] else {}
        self.assertEqual([found["family"] for found in self.releases(lambda _: '<a href="27.04/">', probe)], ["good"])

    def test_a_dripping_listing_ends(self):
        self.serve(slow=drip())
        fetch = lambda url: network.fetch_text("https://h.test/slow") if "h.test" in url else '<a href="27.04/">'
        with mock.patch.object(watch, "WATCH_SECONDS", 0.5):
            started = time.monotonic()
            self.assertEqual([found["family"] for found in self.releases(fetch)], ["good"])
        self.assertLess(time.monotonic() - started, 5)


class PagesInsteadOfImages(Strange):
    PAGE = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 4\r\nLast-Modified: Thu, 17 Sep 2026 10:00:00 GMT\r\n\r\nwait"

    def test_the_hash_of_a_page_is_never_computed(self):
        self.serve(**{"t.iso": self.PAGE})
        with self.assertRaisesRegex(network.SourceError, "a web page instead of a file"):
            hashes.hash_url("https://h.test/t.iso")
        source = dict(BARE_SOURCE, direct="https://h.test/t.iso", version="1")
        with self.assertRaisesRegex(network.SourceError, "a web page instead of a file"):
            sources.resolve(source, compute=lambda _: self.fail("computed"))


if __name__ == "__main__":
    unittest.main()
