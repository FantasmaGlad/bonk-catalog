#!/usr/bin/env python3
import concurrent.futures
import subprocess
import threading
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from catalog import build, kept, network
from fixtures import SOURCE

build.RETRY_PAUSE = 0
NO_ANSWER = mock.patch.object(kept, "request", side_effect=OSError("no network in this test"))


def setUpModule():
    NO_ANSWER.start()
    unittest.addModuleCleanup(NO_ANSWER.stop)


class Building(unittest.TestCase):
    def test_failed_source_keeps_its_last_entry_marked_stale(self):
        old = {"id": SOURCE["id"], "url": "https://old/", "status": "online", "checked": "1970-01-01"}
        previous = {"images": [old]}
        with mock.patch.object(build, "resolve", side_effect=network.SourceError("down")):
            catalog, failures = build.build([SOURCE], [], {}, previous, 100)
        self.assertEqual(catalog["images"], [dict(old, status="stale")])
        self.assertEqual(failures, [{"id": SOURCE["id"], "error": "down"}])
        self.assertEqual(catalog["sequence"], 100)
        self.assertEqual(catalog["expires_unix"], 100 + build.LIFETIME_SECONDS)

    def test_a_resolved_link_is_online_and_dated(self):
        with mock.patch.object(build, "resolve", return_value={"id": SOURCE["id"], "url": "https://new/"}):
            catalog, _ = build.build([SOURCE], [], {}, {}, 86400 * 2)
        self.assertEqual(catalog["images"][0]["status"], "online")
        self.assertEqual(catalog["images"][0]["checked"], "1970-01-03")

    def test_an_image_proved_by_the_bench_carries_its_boot(self):
        proof = {"firmware": ["bios", "uefi"], "proved": {"date": "2026-11-23", "bench": "https://run"}}
        with mock.patch.object(build, "resolve", return_value={"id": SOURCE["id"], "url": "https://new/"}):
            catalog, _ = build.build([SOURCE], [], {}, {}, 100, proofs={SOURCE["id"]: proof})
            unproved, _ = build.build([SOURCE], [], {}, {}, 100, proofs={"other": proof})
        self.assertEqual(catalog["images"][0]["boot"], proof)
        self.assertNotIn("boot", unproved["images"][0])

    def test_an_iso_a_vault_family_starts_carries_it(self):
        coverage = {SOURCE["id"]: {"family": "debian_live", "checked": "2026-11-30"}}
        with mock.patch.object(build, "resolve", return_value={"id": SOURCE["id"], "url": "https://new/"}):
            catalog, _ = build.build([SOURCE], [], {}, {}, 100, coverage=coverage)
            unmeasured, _ = build.build([SOURCE], [], {}, {}, 100)
        self.assertEqual(catalog["images"][0]["vault_family"], "debian_live")
        self.assertNotIn("vault_family", unmeasured["images"][0])

    def test_sources_keep_their_order_when_read_side_by_side(self):
        sources = [dict(SOURCE, id=f"s{n}") for n in range(20)]

        def resolve(source, **_):
            time.sleep(0.001 * (20 - int(source["id"][1:])))
            return {"id": source["id"]}

        with mock.patch.object(build, "resolve", side_effect=resolve):
            catalog, _ = build.build(sources, [], {}, {}, 100)
        self.assertEqual([image["id"] for image in catalog["images"]], [source["id"] for source in sources])

    def test_a_network_error_is_tried_once_more(self):
        calls = []

        def resolve(source, **_):
            calls.append(source["id"])
            if len(calls) == 1:
                raise OSError("dropped")
            return {"id": source["id"]}

        with mock.patch.object(build, "resolve", side_effect=resolve):
            catalog, failures = build.build([SOURCE], [], {}, {}, 100)
        self.assertEqual((len(calls), failures), (2, []))
        self.assertEqual(catalog["images"][0]["status"], "online")

    def test_a_source_stale_for_more_than_a_month_leaves_the_catalog(self):
        day = 86400
        fresh = {"id": "a", "url": "https://a/", "checked": "1970-01-30"}
        old = {"id": "b", "url": "https://b/", "checked": "1970-01-01"}
        with mock.patch.object(build, "resolve", side_effect=network.SourceError("gone")):
            catalog, failures = build.build(
                [dict(SOURCE, id="a"), dict(SOURCE, id="b")], [], {}, {"images": [fresh, old]}, 31 * day
            )
        self.assertEqual([image["id"] for image in catalog["images"]], ["a"])
        self.assertEqual(failures[1], {"id": "b", "error": "gone; removed after 31 days without a good read"})

    def test_failed_source_without_history_is_left_out(self):
        with mock.patch.object(build, "resolve", side_effect=OSError("down")):
            catalog, failures = build.build([SOURCE], [], {}, {}, 100)
        self.assertEqual(catalog["images"], [])
        self.assertEqual(len(failures), 1)


class Families(unittest.TestCase):
    def test_a_flavour_names_its_parent_and_its_logo_source(self):
        family = {"id": "kubuntu", "name": "Kubuntu", "category": "ubuntu", "icon": "kubuntu.png",
                  "parent": "ubuntu", "icon_source": "https://kubuntu.org/"}
        entry = build.family_entry(family, {"kubuntu.png": "c" * 64})
        self.assertEqual(entry["parent"], "ubuntu")
        self.assertEqual(entry["icon"], "icons/kubuntu.png")
        self.assertNotIn("homepage", entry)

    def test_the_first_previous_catalog_that_answers_is_read(self):
        answers = {"https://c/v2/": OSError("404"), "https://c/v1/": b'{"images": []}', "https://c/v1/.sig": b"s"}

        def fetch(url):
            answer = answers[url]
            if isinstance(answer, Exception):
                raise answer
            return answer

        with mock.patch.object(build, "fetch_bytes", side_effect=fetch), mock.patch.object(
            build, "signed", return_value=True
        ):
            self.assertEqual(build.previous_catalog(["https://c/v2/", "https://c/v1/"], []), {"images": []})
            self.assertEqual(build.previous_catalog(None, []), {})

    def test_a_previous_catalog_is_read_again_after_a_network_error(self):
        answers = [OSError("reset"), b'{"images": []}', b"s"]
        with mock.patch.object(build, "fetch_bytes", side_effect=answers), mock.patch.object(
            build, "signed", return_value=True
        ):
            self.assertEqual(build.previous_catalog(["https://c/"], []), {"images": []})

    def test_a_pair_served_from_two_publications_is_read_once_more(self):
        old, new = b'{"images": [1]}', b'{"images": [2]}'
        genuine = {(old, b"old"), (new, b"new")}
        with mock.patch.object(build, "signed", side_effect=lambda manifest, signature, _: (manifest, signature) in genuine):
            for answers, expected in (
                ([new, b"old", new, b"new"], {"images": [2]}),
                ([old, b"new", new, b"new"], {"images": [2]}),
                ([new, b"old", new, b"old"], None), ([new, b"forged", new, b"forged"], None),
            ):
                with mock.patch.object(build, "fetch_bytes", side_effect=answers) as fetch:
                    self.assertEqual(build.previous_catalog(["https://c/"], []), expected, answers)
                self.assertEqual(fetch.call_count, 4)

    def test_no_previous_catalog_read_is_told_apart_from_none_asked(self):
        with mock.patch.object(build, "fetch_bytes", side_effect=OSError("down")) as fetch:
            self.assertIsNone(build.previous_catalog(["https://c/"], []))
        self.assertEqual(fetch.call_count, 2)

    def test_only_a_signed_previous_catalog_is_trusted(self):
        with tempfile.TemporaryDirectory() as folder:
            key, public = Path(folder, "k.pem"), Path(folder, "p.pem")
            subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", key], check=True)
            subprocess.run(["openssl", "pkey", "-in", key, "-pubout", "-out", public], check=True)
            manifest = Path(folder, "m")
            manifest.write_bytes(b'{"images": [{"id": "a"}]}')
            subprocess.run(
                ["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", manifest, "-out", Path(folder, "s")],
                check=True,
            )
            signature = Path(folder, "s").read_bytes()
            pages = {"https://c/": manifest.read_bytes(), "https://c/.sig": signature}
            with mock.patch.object(build, "fetch_bytes", side_effect=pages.__getitem__):
                self.assertEqual(build.previous_catalog(["https://c/"], [public]), {"images": [{"id": "a"}]})
            pages["https://c/"] = b'{"images": [{"id": "b"}]}'
            with mock.patch.object(build, "fetch_bytes", side_effect=pages.__getitem__):
                self.assertIsNone(build.previous_catalog(["https://c/"], [public]))


class ReadOnce(unittest.TestCase):
    def test_an_address_is_read_once_even_side_by_side(self):
        calls = []
        gate = threading.Event()

        def read(url):
            calls.append(url)
            gate.wait(1)
            return url.upper()

        memo = network.Memo(read)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(memo, ["https://a/SUMS"] * 4 + ["https://b/SUMS"]))
            gate.set()
        self.assertEqual(results, ["HTTPS://A/SUMS"] * 4 + ["HTTPS://B/SUMS"])
        self.assertEqual(sorted(calls), ["https://a/SUMS", "https://b/SUMS"])

    def test_a_failure_is_not_kept(self):
        answers = iter([OSError("reset"), "listing"])

        def read(url):
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        memo = network.Memo(read)
        with self.assertRaises(OSError):
            memo("https://a/")
        self.assertEqual(memo("https://a/"), "listing")

    def test_sources_of_one_build_share_their_reads(self):
        fetched = []

        def resolve(source, fetch, fetch_raw, **_):
            fetch("https://mirror/SHA256SUMS")
            fetch_raw("https://mirror/SHA256SUMS.gpg")
            return {"id": source["id"], "url": "https://mirror/" + source["id"]}

        sources = [dict(SOURCE, id=f"image-{n}") for n in range(3)]
        with mock.patch.object(build, "resolve", side_effect=resolve), mock.patch.object(
            build, "fetch_text", side_effect=lambda url: fetched.append(url) or ""
        ), mock.patch.object(build, "fetch_bytes", side_effect=lambda url: fetched.append(url) or b""):
            catalog, _ = build.build(sources, [], {}, {}, 100)
        self.assertEqual(len(catalog["images"]), 3)
        self.assertEqual(sorted(fetched), ["https://mirror/SHA256SUMS", "https://mirror/SHA256SUMS.gpg"])


class PublicationLoad(unittest.TestCase):
    def test_a_host_never_sees_more_than_its_slots(self):
        lock, running, peak = threading.Lock(), [0], [0]

        def resolve(source, **_):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.05)
            with lock:
                running[0] -= 1
            return {"id": source["id"], "url": "https://same.host/" + source["id"]}

        sources = [dict(SOURCE, id=f"image-{n}", base="https://same.host/") for n in range(8)]
        with mock.patch.object(build, "resolve", side_effect=resolve):
            catalog, _ = build.build(sources, [], {}, {}, 100)
        self.assertEqual(len(catalog["images"]), 8)
        self.assertEqual(peak[0], build.PER_HOST)

    def test_an_image_past_the_hash_budget_waits_without_a_failure(self):
        def resolve(source, compute, **_):
            return {"id": source["id"], "url": "https://x/" + source["id"], "sha256": compute("https://x/" + source["id"])}

        previous = {"images": [{"id": "image-2", "url": "https://x/old"}]}
        sources = [dict(SOURCE, id=f"image-{n}") for n in range(3)]
        with mock.patch.object(build, "resolve", side_effect=resolve), mock.patch.object(
            build, "COMPUTE_LIMIT", 2
        ), mock.patch.object(build, "WORKERS", 1):
            catalog, failures = build.build(sources, [], {}, previous, 100, compute=lambda url: "a" * 64)
        self.assertEqual(failures, [])
        self.assertEqual([(i["id"], i["status"]) for i in catalog["images"]],
                         [("image-0", "online"), ("image-1", "online"), ("image-2", "stale")])

    def test_without_a_previous_catalog_an_image_past_the_budget_is_lost(self):
        def resolve(source, compute, **_):
            return {"id": source["id"], "url": "https://x/" + source["id"], "sha256": compute("https://x/" + source["id"])}

        sources = [dict(SOURCE, id=f"image-{n}") for n in range(3)]
        with mock.patch.object(build, "resolve", side_effect=resolve), mock.patch.object(
            build, "COMPUTE_LIMIT", 2
        ), mock.patch.object(build, "WORKERS", 1):
            catalog, failures = build.build(sources, [], {}, {}, 100, compute=lambda url: "a" * 64)
        self.assertEqual(failures, [])
        self.assertEqual([image["id"] for image in catalog["images"]], ["image-0", "image-1"])


if __name__ == "__main__":
    unittest.main()
