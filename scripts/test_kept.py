#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import hashlib
import unittest
import urllib.error
from unittest import mock

from catalog import build, kept, limits, network
from fixtures import SOURCE
from test_network import BAD_STATUS, STRANGE_LOCATIONS, LocalServer, moved, ok

DAY = 86400
OLD = {"id": SOURCE["id"], "version": "26.04.1", "url": "https://h.test/old.iso", "size_bytes": 10**9, "checked": "1970-01-10"}
NOW = 10 * DAY


def head(status, *headers):
    return "\r\n".join([f"HTTP/1.1 {status}", *headers, "", ""]).encode("latin-1")


class Published(LocalServer):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(build, "RETRY_PAUSE", 0), mock.patch.object(kept, "RETRY_PAUSE", 0)):
            patch.start()
            self.addCleanup(patch.stop)

    def publish(self, error=None, image=None, old=OLD, source=SOURCE):
        with mock.patch.object(build, "resolve", side_effect=error, return_value=image):
            return build.build([source], [], {}, {"images": [old]}, NOW)


class Entries(Published):
    def test_an_image_the_publisher_removed_leaves_at_once(self):
        for status in ("404 Not Found", "410 Gone"):
            self.serve(**{"old.iso": head(status, "Content-Length: 0")})
            catalog, failures = self.publish(network.SourceError("no address"))
            self.assertEqual(catalog["images"], [], status)
            self.assertIn(f"no address; removed: https://h.test/old.iso: HTTP {status[:3]}", failures[0]["error"])

    def test_an_image_of_another_size_leaves_at_once(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 1000000001")})
        catalog, failures = self.publish(network.SourceError("no address"))
        self.assertEqual(catalog["images"], [])
        self.assertIn("1000000001 bytes instead of 1000000000", failures[0]["error"])

    def test_a_page_a_redirect_out_of_https_or_a_strange_answer_keeps_the_image_stale(self):
        for answer in (
            head("200 OK", "Content-Type: text/html; charset=utf-8", "Content-Length: 512"),
            head("200 OK", "Content-Type: application/json", "Content-Length: 34"),
            head("200 OK", "Content-Length: 0"), head("200 OK", "Content-Length: \xb2"), head("200 OK"),
            moved("http://h.test/maintenance"), *map(moved, STRANGE_LOCATIONS),
        ):
            self.serve(**{"old.iso": answer})
            catalog, failures = self.publish(network.SourceError("no address"))
            self.assertEqual(catalog["images"], [dict(OLD, status="stale")], answer)
            self.assertEqual(failures, [{"id": SOURCE["id"], "error": "no address"}], answer)

    def test_a_file_too_small_to_be_the_image_keeps_it_stale(self):
        small = dict(OLD, size_bytes=12 << 20)
        for old, length in ((OLD, 17), (OLD, 9 * 10**6), (small, 17), (small, 200_000)):
            for kind in ("text/plain", "application/octet-stream", ""):
                self.serve(**{"old.iso": head("200 OK", *([f"Content-Type: {kind}"] if kind else []), f"Content-Length: {length}")})
                catalog, failures = self.publish(network.SourceError("no address"), old=old)
                self.assertEqual(catalog["images"], [dict(old, status="stale")], (length, kind))
                self.assertEqual(failures, [{"id": SOURCE["id"], "error": "no address"}])

    def test_a_smaller_image_still_takes_the_place_of_the_other(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Type: text/plain", "Content-Length: 20000000")})
        catalog, failures = self.publish(network.SourceError("no address"))
        self.assertEqual(catalog["images"], [])
        self.assertIn("20000000 bytes instead of 1000000000", failures[0]["error"])

    def test_a_message_read_as_a_new_image_does_not_replace_the_published_one(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 17")})
        catalog, failures = self.publish(image=dict(OLD, size_bytes=17, sha256="b" * 64), old=dict(OLD, sha256="a" * 64))
        self.assertEqual(catalog["images"], [dict(OLD, sha256="a" * 64, status="stale")])
        self.assertIn("https://h.test/old.iso: 17 bytes, too small for an image published with 1000000000", failures[0]["error"])

    def test_a_message_read_as_the_first_file_of_a_source_is_not_published(self):
        image = dict(OLD, sha256="b" * 64)
        for size, images in ((17, 0), ((1 << 20) - 1, 0), (1 << 20, 1)):
            with self.subTest(size), mock.patch.object(build, "resolve", return_value=dict(image, size_bytes=size)):
                catalog, failures = build.build([SOURCE], [], {}, {}, NOW)
                self.assertEqual((len(catalog["images"]), len(failures)), (images, 1 - images))
                if failures:
                    self.assertEqual(failures[0]["error"], f"https://h.test/old.iso: {size} bytes, too small for an image")

    def test_a_page_in_place_of_the_image_is_kept_thirty_days_at_most(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Type: text/html")})
        for day, kept_images in ((39, 1), (40, 0)):
            with mock.patch(f"{__name__}.NOW", day * DAY):
                catalog, failures = self.publish(network.SourceError("no address"))
            self.assertEqual(len(catalog["images"]), kept_images, day)
        self.assertIn("removed after 31 days without a good read", failures[0]["error"])

    def test_an_unreachable_publisher_keeps_the_image_stale(self):
        for answer in (head("503 Unavailable"), head("429 Too Many Requests"), head("403 Forbidden"), BAD_STATUS):
            self.serve(**{"old.iso": answer})
            catalog, failures = self.publish(network.SourceError("no address"))
            self.assertEqual(catalog["images"], [dict(OLD, status="stale")], answer)
            self.assertEqual(failures, [{"id": SOURCE["id"], "error": "no address"}])

    def test_a_timeout_a_name_or_a_certificate_error_keeps_the_image_stale(self):
        for error in (TimeoutError("timed out"), urllib.error.URLError("name"), urllib.error.URLError("CERTIFICATE_VERIFY_FAILED")):
            with mock.patch.object(kept, "request", side_effect=error):
                catalog, failures = self.publish(error)
            self.assertEqual(catalog["images"], [dict(OLD, status="stale")])
            self.assertEqual(failures, [{"id": SOURCE["id"], "error": str(error), "unreachable_days": 1}])

    def test_a_server_in_trouble_counts_as_out_of_reach_but_a_refusal_does_not(self):
        self.serve(**{"old.iso": head("503 Unavailable")})
        for code, days in ((500, 1), (503, 1), (520, 1), (408, 1), (429, 1), (403, None), (404, None)):
            _, failures = self.publish(urllib.error.HTTPError(SOURCE["base"], code, "reason", {}, None))
            self.assertEqual(failures[0].get("unreachable_days"), days, code)

    def test_the_same_file_stays_stale_and_its_source_is_reported(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 1000000000", "Content-Type: application/octet-stream")})
        catalog, failures = self.publish(network.SourceError("no address"))
        self.assertEqual(catalog["images"], [dict(OLD, status="stale")])
        self.assertEqual(failures, [{"id": SOURCE["id"], "error": "no address"}])

    def test_a_file_changed_under_the_same_address_and_hash_is_not_published(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 1000000001")})
        old = dict(OLD, sha256="a" * 64)
        catalog, failures = self.publish(image=dict(old, size_bytes=10**9 + 1), old=old)
        self.assertEqual(catalog["images"], [])
        self.assertIn("1000000001 bytes under the hash published with 1000000000", failures[0]["error"])

    def test_one_missing_answer_is_asked_again_before_the_removal(self):
        answers = iter([urllib.error.HTTPError(OLD["url"], 404, "Not Found", {}, None), TimeoutError("timed out")])
        with mock.patch.object(kept, "request", side_effect=lambda *_: (_ for _ in ()).throw(next(answers))):
            catalog, _ = self.publish(network.SourceError("no address"))
        self.assertEqual(catalog["images"], [dict(OLD, status="stale")])

    def test_an_image_removed_while_the_new_one_waits_for_its_hash_is_reported(self):
        self.serve(**{"old.iso": head("404 Not Found", "Content-Length: 0")})
        catalog, failures = self.publish(limits.Deferred("budget"))
        self.assertEqual(catalog["images"], [])
        self.assertEqual(failures, [{"id": SOURCE["id"], "error": "budget; removed: https://h.test/old.iso: HTTP 404"}])

    def test_an_image_waiting_for_its_hash_leaves_after_thirty_days_too(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 1000000000")})
        self.assertEqual(self.publish(limits.Deferred("budget"))[1], [])
        with mock.patch(f"{__name__}.NOW", 40 * DAY):
            catalog, failures = self.publish(limits.Deferred("budget"))
        self.assertEqual(catalog["images"], [])
        self.assertIn("budget; removed after 31 days", failures[0]["error"])

    def test_a_removed_official_page_leaves_too(self):
        old = {"id": SOURCE["id"], "official_page": "https://h.test/download", "checked": "1970-01-10"}
        self.serve(download=head("404 Not Found", "Content-Length: 0"))
        self.assertEqual(self.publish(network.SourceError("x"), old=old)[0]["images"], [])
        self.serve(download=head("200 OK", "Content-Type: text/html"))
        self.assertEqual(self.publish(network.SourceError("x"), old=old)[0]["images"], [dict(old, status="stale")])


class Withdrawn(Published):
    HASH = hashlib.sha256(b"good").hexdigest()
    IMAGE = {"id": SOURCE["id"], "version": "26.04.1", "released": "1970-01-05", "url": "https://h.test/old.iso", "sha256": HASH}

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(kept, "SMALLEST_IMAGE", 1, create=True)
        patch.start()
        self.addCleanup(patch.stop)

    def next(self, catalog, size, released="1970-01-11", **changes):
        image = dict(self.IMAGE, size_bytes=size, released=released, **changes)
        with mock.patch.object(build, "resolve", return_value=image):
            return build.build([SOURCE], [], {}, catalog, NOW)

    def changed(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 5")})
        catalog, _ = self.next({"images": [dict(self.IMAGE, size_bytes=4, checked="1970-01-10")]}, 5)
        self.assertEqual(catalog["images"], [])
        return catalog

    def test_a_changed_image_does_not_return_with_the_hash_of_the_old_file(self):
        catalog = self.changed()
        self.serve(**{"old.iso": ok(b"wrong")})
        for _ in range(3):
            self.server.seen.clear()
            catalog, failures = self.next(catalog, 5)
            self.assertEqual(catalog["images"], [])
            self.assertIn("https://h.test/old.iso: does not match the publisher's sha256", failures[0]["error"])
        self.assertEqual(self.server.seen, [])

    def test_a_changed_image_returns_with_a_new_hash(self):
        catalog, failures = self.next(self.changed(), 5, sha256="b" * 64)
        self.assertEqual((catalog["images"][0]["status"], failures), ("online", []))
        self.assertNotIn("withdrawn", catalog)

    def test_a_changed_image_returns_once_its_file_gives_the_published_hash(self):
        catalog = self.changed()
        self.serve(**{"old.iso": ok(b"wrong")})
        catalog, _ = self.next(catalog, 5)
        self.serve(**{"old.iso": ok(b"good")})
        catalog, failures = self.next(catalog, 4, released="1970-01-12")
        self.assertEqual(([i["sha256"] for i in catalog["images"]], failures), ([self.HASH], []))
        self.assertNotIn("withdrawn", catalog)

    def test_a_page_or_a_cut_download_does_not_condemn_the_file(self):
        catalog = self.changed()
        for answer in (head("200 OK", "Content-Type: text/html", "Content-Length: 0"), head("200 OK", "Content-Length: 4")):
            self.serve(**{"old.iso": answer})
            catalog, failures = self.next(catalog, 4)
            self.assertEqual((catalog["images"], len(failures)), ([], 1))
        self.serve(**{"old.iso": ok(b"good")})
        self.assertEqual(len(self.next(catalog, 4)[0]["images"]), 1)

    def test_a_missing_image_returns_at_once_with_the_same_file_only(self):
        self.serve(**{"old.iso": head("404 Not Found", "Content-Length: 0")})
        catalog, _ = self.publish(network.SourceError("no address"), old=dict(self.IMAGE, size_bytes=4, checked="1970-01-10"))
        self.assertEqual(catalog["images"], [])
        self.server.seen.clear()
        self.assertEqual(len(self.next(catalog, 4)[0]["images"]), 1)
        self.assertEqual(self.server.seen, [])
        self.serve(**{"old.iso": ok(b"wrong")})
        self.assertEqual(self.next(catalog, 5)[0]["images"], [])

    def test_a_withdrawn_image_is_remembered_and_reported_while_its_source_fails(self):
        catalog = self.changed()
        for error in (network.SourceError("no address"), limits.Deferred("budget"), TimeoutError("timed out"), KeyError("odd")):
            with mock.patch.object(build, "resolve", side_effect=error):
                after, failures = build.build([SOURCE], [], {}, catalog, NOW)
            self.assertEqual((after["images"], after["withdrawn"]), ([], catalog["withdrawn"]))
            self.assertEqual([failure["id"] for failure in failures], [SOURCE["id"]], error)


class LowerVersions(Published):
    LOWER = dict(OLD, version="26.04", url="https://h.test/new.iso")

    def setUp(self):
        super().setUp()
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 1000000000")})

    def test_a_lower_version_is_reported_and_the_published_one_kept(self):
        catalog, failures = self.publish(image=dict(self.LOWER, version="25.10"))
        self.assertEqual(catalog["images"], [dict(OLD, status="stale")])
        self.assertEqual(failures, [{"id": SOURCE["id"], "error": "version 25.10 is lower than the published 26.04.1"}])

    def test_a_lower_version_is_published_and_reported_when_the_other_is_gone(self):
        self.serve(**{"old.iso": head("404 Not Found", "Content-Length: 0")})
        catalog, failures = self.publish(image=dict(self.LOWER, version="25.10"))
        self.assertEqual([(i["version"], i["status"]) for i in catalog["images"]], [("25.10", "online")])
        self.assertIn("version 25.10 is lower than the published 26.04.1", failures[0]["error"])

    def test_a_published_version_the_source_sets_aside_gives_way(self):
        source = dict(SOURCE, skipped={"26.04.1": "withdrawn by the publisher"})
        catalog, failures = self.publish(image=dict(self.LOWER, version="25.10"), source=source)
        self.assertEqual((catalog["images"][0]["version"], failures), ("25.10", []))

    def test_another_spelling_or_no_number_is_not_lower(self):
        for before, after in (("26.04.0", "26.04"), ("rolling", "2026"), ("2026", "rolling"), ("20261220", "20261220")):
            catalog, failures = self.publish(image=dict(self.LOWER, version=after), old=dict(OLD, version=before))
            self.assertEqual((catalog["images"][0]["version"], failures), (after, []))


if __name__ == "__main__":
    unittest.main()
