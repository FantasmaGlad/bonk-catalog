#!/usr/bin/env python3
import unittest
import urllib.error
from unittest import mock

from catalog import build, kept, limits, network
from fixtures import SOURCE
from test_network import BAD_STATUS, LocalServer

DAY = 86400
OLD = {"id": SOURCE["id"], "version": "26.04.1", "url": "https://h.test/old.iso", "size_bytes": 1000, "checked": "1970-01-10"}
NOW = 10 * DAY


def head(status, *headers):
    return "\r\n".join([f"HTTP/1.1 {status}", *headers, "", ""]).encode()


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
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 1001")})
        catalog, failures = self.publish(network.SourceError("no address"))
        self.assertEqual(catalog["images"], [])
        self.assertIn("1001 bytes instead of 1000", failures[0]["error"])

    def test_a_web_page_in_place_of_the_image_removes_it(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Type: text/html; charset=utf-8")})
        catalog, failures = self.publish(network.SourceError("no address"))
        self.assertEqual(catalog["images"], [])
        self.assertIn("a web page instead of the image", failures[0]["error"])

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

    def test_the_same_file_stays_stale_and_its_source_is_reported(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 1000", "Content-Type: application/octet-stream")})
        catalog, failures = self.publish(network.SourceError("no address"))
        self.assertEqual(catalog["images"], [dict(OLD, status="stale")])
        self.assertEqual(failures, [{"id": SOURCE["id"], "error": "no address"}])

    def test_a_file_changed_under_the_same_address_and_hash_is_not_published(self):
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 1001")})
        old = dict(OLD, sha256="a" * 64)
        catalog, failures = self.publish(image=dict(old, size_bytes=1001), old=old)
        self.assertEqual(catalog["images"], [])
        self.assertIn("1001 bytes under the hash published with 1000", failures[0]["error"])

    def test_one_missing_answer_is_asked_again_before_the_removal(self):
        answers = iter([urllib.error.HTTPError(OLD["url"], 404, "Not Found", {}, None), TimeoutError("timed out")])
        with mock.patch.object(kept, "request", side_effect=lambda *_: (_ for _ in ()).throw(next(answers))):
            catalog, _ = self.publish(network.SourceError("no address"))
        self.assertEqual(catalog["images"], [dict(OLD, status="stale")])

    def test_an_image_waiting_for_its_hash_is_checked_too(self):
        self.serve(**{"old.iso": head("404 Not Found", "Content-Length: 0")})
        self.assertEqual(self.publish(limits.Deferred("budget"))[0]["images"], [])
        self.assertEqual(self.publish(limits.Deferred("budget"))[1], [])

    def test_a_removed_official_page_leaves_too(self):
        old = {"id": SOURCE["id"], "official_page": "https://h.test/download", "checked": "1970-01-10"}
        self.serve(download=head("404 Not Found", "Content-Length: 0"))
        self.assertEqual(self.publish(network.SourceError("x"), old=old)[0]["images"], [])
        self.serve(download=head("200 OK", "Content-Type: text/html"))
        self.assertEqual(self.publish(network.SourceError("x"), old=old)[0]["images"], [dict(old, status="stale")])


class LowerVersions(Published):
    LOWER = dict(OLD, version="26.04", url="https://h.test/new.iso")

    def setUp(self):
        super().setUp()
        self.serve(**{"old.iso": head("200 OK", "Content-Length: 1000")})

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
