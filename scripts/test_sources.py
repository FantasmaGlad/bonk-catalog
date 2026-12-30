#!/usr/bin/env python3
import unittest
from unittest import mock

from catalog import network, sources
from fixtures import BARE_SOURCE, HASH_A, HASH_B, SOURCE


class Resolving(unittest.TestCase):
    def test_link_and_hash_come_from_the_publisher(self):
        fetch = lambda url: f"{HASH_A} *ubuntu-26.04.1-desktop-amd64.iso\n"
        image = sources.resolve(SOURCE, fetch, lambda url: (5, "2026-08-01"))
        self.assertEqual(image["url"], "https://example.org/26.04/ubuntu-26.04.1-desktop-amd64.iso")
        self.assertEqual((image["version"], image["sha256"]), ("26.04.1", HASH_A))
        self.assertEqual((image["size_bytes"], image["released"]), (5, "2026-08-01"))

    def test_plain_http_is_refused(self):
        with self.assertRaises(network.SourceError):
            sources.resolve({**SOURCE, "base": "http://example.org/"}, None, None)

    def test_an_official_page_out_of_https_is_refused(self):
        with mock.patch.object(network.urllib.request.OpenerDirector, "open") as opened:
            with self.assertRaisesRegex(network.SourceError, "not https"):
                network.reachable("http://h/p")
        opened.assert_not_called()

    def test_official_page_is_checked_not_downloaded(self):
        source = {
            "id": "w",
            "family": "windows",
            "name": "Windows",
            "channel": "stable",
            "arch": "x86_64",
            "homepage": "https://h/",
            "version": "11",
            "released": "2021-10-05",
            "official_page": "https://p/",
        }
        seen = []
        image = sources.resolve(source, None, None, reach=seen.append)
        self.assertEqual(image["official_page"], "https://p/")
        self.assertEqual(seen, ["https://p/"])


class Listing(unittest.TestCase):
    def test_the_hash_file_is_found_in_the_stable_listing(self):
        source = {
            "id": "f", "family": "f", "name": "F", "channel": "stable", "arch": "x86_64", "homepage": "https://h/",
            "base": "https://mirror/", "listing": "https://primary/",
            "sums_pattern": r"F-\d+-CHECKSUM", "pattern": r"f-(\d+)\.iso",
        }
        pages = {
            "https://primary/": "F-1-CHECKSUM",
            "https://mirror/": "F-1-CHEC..>",
            "https://mirror/F-1-CHECKSUM": f"{HASH_A}  f-1.iso",
        }
        image = sources.resolve(source, fetch=pages.__getitem__, stat=lambda _: (5, "2026-01-02"))
        self.assertEqual(image["url"], "https://mirror/f-1.iso")

    def test_the_image_may_be_offered_from_the_mirrors_of_the_publisher(self):
        source = dict(SOURCE, download_base="https://mirrors.example.org/26.04/")
        listing = f"{HASH_A} *ubuntu-26.04.1-desktop-amd64.iso"
        asked = []
        image = sources.resolve(source, fetch=lambda url: asked.append(url) or listing, stat=lambda _: (5, "2026-01-02"))
        self.assertEqual(asked, ["https://example.org/26.04/SHA256SUMS"])
        self.assertEqual(image["url"], "https://mirrors.example.org/26.04/ubuntu-26.04.1-desktop-amd64.iso")


class Folders(unittest.TestCase):
    SOURCE = {
        "id": "oi", "family": "oi", "name": "OI", "channel": "stable", "arch": "x86_64", "homepage": "https://h/",
        "folders": "https://h/hipster/", "folder_pattern": r"\d{8}",
        "sums_pattern": r"oi-gui-\d{8}\.usb\.sha256sum", "pattern": r"oi-gui-(\d{8})\.usb",
    }

    def test_the_newest_folder_holding_the_image_is_chosen(self):
        pages = {
            "https://h/hipster/": '<a href="./20260430/">x</a><a href="./20261030/">x</a><a href="./20261107/">x</a><a href="./test/">x</a>',
            "https://h/hipster/20261107/": "oi-cloud-20261107.img.zst.sha256sum",
            "https://h/hipster/20261030/": "oi-gui-20261030.usb.sha256sum",
            "https://h/hipster/20261030/oi-gui-20261030.usb.sha256sum": f"{HASH_A}  oi-gui-20261030.usb",
        }
        image = sources.resolve(self.SOURCE, fetch=pages.__getitem__, stat=lambda _: (5, "2026-10-30"))
        self.assertEqual(image["url"], "https://h/hipster/20261030/oi-gui-20261030.usb")
        self.assertEqual((image["version"], image["sha256"]), ("20261030", HASH_A))

    def test_no_folder_with_the_image_is_an_error(self):
        pages = {"https://h/hipster/": '<a href="./20261107/">x</a>', "https://h/hipster/20261107/": "other"}
        with self.assertRaisesRegex(network.SourceError, "no folder holds"):
            sources.resolve(self.SOURCE, fetch=pages.__getitem__, stat=None)


class Sha512(unittest.TestCase):
    SOURCE = dict(SOURCE, id="k", family="k", base="https://k/18.2/", sums="k.iso.sha512sums", pattern=r"k-([\d.]+)\.iso")

    def test_a_sha512_list_is_checked_while_computing_the_sha256(self):
        computed = []
        image = sources.resolve(
            self.SOURCE,
            fetch=lambda _: f"{'c' * 128}  k-18.2.iso",
            stat=lambda _: (5, "2026-01-02"),
            compute=lambda url, algorithm=None, expected=None: computed.append((algorithm, expected)) or HASH_A,
        )
        self.assertEqual(computed, [("sha512", "c" * 128)])
        self.assertEqual(image["sha256"], HASH_A)

    def test_an_unchanged_file_keeps_its_computed_hash(self):
        previous = {"url": "https://k/18.2/k-18.2.iso", "size_bytes": 5, "sha256": HASH_B, "checked_with": f"sha512:{'c' * 128}"}
        image = sources.resolve(
            self.SOURCE,
            fetch=lambda _: f"{'c' * 128}  k-18.2.iso",
            stat=lambda _: (5, "2026-01-02"),
            previous=previous,
            compute=lambda *_: self.fail("downloaded again"),
        )
        self.assertEqual(image["sha256"], HASH_B)


class Read(unittest.TestCase):
    SOURCE = BARE_SOURCE

    def resolve(self, extra, fetch, **kwargs):
        return sources.resolve({**self.SOURCE, **extra}, fetch=fetch, stat=lambda _: (5, "2026-01-02"), **kwargs)

    def test_address_and_hash_from_a_json_answer(self):
        answer = f'{{"url":"https://h/a-7.iso","sha_sum":"{HASH_A}"}}'
        image = self.resolve(
            {"page": "https://h/j", "pattern": r'"url":"(?P<url>[^"]*a-(?P<version>\d+)\.iso)","sha_sum":"(?P<sha256>\w+)"'},
            lambda _: answer,
        )
        self.assertEqual((image["url"], image["version"], image["sha256"]), ("https://h/a-7.iso", "7", HASH_A))

    def test_newest_takes_the_highest_version_of_a_listing(self):
        listing = '<a href="a_9.2_x.img">a</a><a href="a_26.8.3_x.img">a</a><a href="a_26.2_x.img">a</a>'
        image = self.resolve(
            {"page": "https://h/l/", "pattern": r'href="(?P<url>a_(?P<version>[\d.]+)_x\.img)"', "url_prefix": "https://h/l/", "newest": True},
            lambda _: listing,
            compute=lambda *_: HASH_A,
        )
        self.assertEqual(image["url"], "https://h/l/a_26.8.3_x.img")

    def test_newest_by_orders_a_revision_after_the_version(self):
        listing = "".join(f'<a href="Z-{name}.iso">' for name in ("18-Core-r1", "18-Core-r3", "18.1-Core", "17.3-Core-r2", "17.3-Core"))
        source = {"page": "https://h/l/", "url_prefix": "https://h/l/", "newest": True, "newest_by": ["version", "revision"]}
        for release, expected in (("18", "Z-18.1-Core.iso"), ("17", "Z-17.3-Core-r2.iso")):
            with self.subTest(release=release):
                pattern = rf'href="(?P<url>Z-(?P<version>{release}(?:\.\d+)?)-Core(?:-r(?P<revision>\d+))?\.iso)"'
                image = self.resolve(dict(source, pattern=pattern), lambda _: listing, compute=lambda *_: HASH_A)
                self.assertEqual(image["url"], "https://h/l/" + expected)

    def test_a_share_listing_gives_the_address_and_the_hash_file_by_number(self):
        listing = '{"data":[{"id":686,"name":"G-QUAKE.iso","type":"file"},{"id":687,"name":"G-QUAKE.iso.sha256sum"}]}'
        pages = {"https://k/559": listing, "https://k/687/download": f"{HASH_A}  G-QUAKE.iso"}
        image = self.resolve(
            {
                "page": "https://k/559",
                "pattern": r'"id":(?P<iso>\d+),"name":"(?P<file>G-(?P<version>[A-Z]+)\.iso)",.*?"id":(?P<sums>\d+),"name":"G-[A-Z]+\.iso\.sha256sum"',
                "url_template": "https://k/{iso}/download",
                "hash_template": "https://k/{sums}/download",
            },
            pages.__getitem__,
        )
        self.assertEqual((image["url"], image["version"], image["sha256"]), ("https://k/686/download", "QUAKE", HASH_A))
        self.assertEqual(image["file_name"], "G-QUAKE.iso")

    def test_an_address_ending_with_its_file_name_gets_no_file_name(self):
        listing = '<a href="a_9.2_x.img">a</a>'
        image = self.resolve(
            {"page": "https://h/l/", "pattern": r'href="(?P<url>(?P<file>a_(?P<version>[\d.]+)_x\.img))"', "url_prefix": "https://h/l/"},
            lambda _: listing,
            compute=lambda *_: HASH_A,
        )
        self.assertNotIn("file_name", image)

    def test_a_listed_name_with_spaces_is_encoded_and_kept_under_the_source_file_name(self):
        listing = '"name":"tiny10 x64 23h2.iso","sha1":"' + "e" * 40 + '"'
        image = self.resolve(
            {"page": "https://a/m", "pattern": r'"name":"(?P<file>tiny10 x64 (?P<version>\w+)\.iso)","sha1":"(?P<sha1>\w{40})"',
             "url_template": "https://a/d/{file}", "file_name": "tiny10-x64-{version}.iso"},
            lambda _: listing,
            compute=lambda *_: HASH_A,
        )
        self.assertEqual(image["url"], "https://a/d/tiny10%20x64%2023h2.iso")
        self.assertEqual(image["file_name"], "tiny10-x64-23h2.iso")

    def test_a_listed_name_that_is_not_a_plain_file_name_is_refused(self):
        listing = '{"data":[{"id":686,"name":"../G.iso"}]}'
        with self.assertRaises(network.SourceError):
            self.resolve(
                {"page": "https://k/559", "pattern": r'"id":(?P<iso>\d+),"name":"(?P<file>[^"]+)"', "url_template": "https://k/{iso}/download", "version": "1"},
                lambda _: listing,
                compute=lambda *_: HASH_A,
            )

    def test_a_listed_sha1_is_checked_while_computing_the_sha256(self):
        page = '<a href="t-0m41.1.iso">t</a> (sha1 hash: 3688C1EC893F61C3A5EBC54AA3896545F4DB270F)'
        seen = []
        image = self.resolve(
            {"page": "https://h/d", "pattern": r'href="(?P<url>t-(?P<version>0m[\d.]+)\.iso)".*?sha1 hash: (?P<sha1>[0-9A-Fa-f]{40})', "url_prefix": "https://h/"},
            lambda _: page,
            compute=lambda *args: seen.append(args) or HASH_A,
        )
        self.assertEqual(image["sha256"], HASH_A)
        self.assertEqual(seen, [("https://h/t-0m41.1.iso", "sha1", "3688c1ec893f61c3a5ebc54aa3896545f4db270f")])

    def test_an_unchanged_file_with_a_listed_sha1_is_not_downloaded_again(self):
        page = '<a href="t-0m41.1.iso">t</a> (sha1 hash: 3688C1EC893F61C3A5EBC54AA3896545F4DB270F)'
        source = {"page": "https://h/d", "pattern": r'href="(?P<url>t-(?P<version>0m[\d.]+)\.iso)".*?sha1 hash: (?P<sha1>[0-9A-Fa-f]{40})', "url_prefix": "https://h/"}
        seen = []
        image = self.resolve(
            source,
            lambda _: page,
            previous={"url": "https://h/t-0m41.1.iso", "size_bytes": 5, "sha256": HASH_B, "checked_with": "sha1:3688c1ec893f61c3a5ebc54aa3896545f4db270f"},
            compute=lambda *args: seen.append(args) or HASH_A,
        )
        self.assertEqual((image["sha256"], seen), (HASH_B, []))
        changed = self.resolve(
            source,
            lambda _: page,
            previous={"url": "https://h/t-0m41.1.iso", "size_bytes": 4, "sha256": HASH_B},
            compute=lambda *args: seen.append(args) or HASH_A,
        )
        self.assertEqual((changed["sha256"], len(seen)), (HASH_A, 1))

    def test_a_date_the_publisher_writes_in_its_page_wins_over_the_mirror_date(self):
        page = '<a href="b-2023.04.01.iso">b</a> <td itemprop="datePublished">2023.04.01</td> <td>' + "d" * 40 + "</td>"
        pattern = r'href="(?P<url>b-(?P<version>[\d.]+)\.iso)".*?datePublished">(?P<released>[\d.]+)<.*?<td>(?P<sha1>\w{40})'
        image = self.resolve(
            {"page": "https://h/d", "pattern": pattern, "url_prefix": "https://h/"},
            lambda _: page,
            compute=lambda *_: HASH_A,
        )
        self.assertEqual(image["released"], "2023-04-01")

    def test_a_page_date_that_is_not_a_date_is_refused(self):
        for written in ("2023.13.01", "April 2023"):
            with self.subTest(written=written), self.assertRaises(network.SourceError):
                self.resolve(
                    {"page": "https://h/d", "pattern": r'href="(?P<url>b\.iso)" (?P<released>[^<]+)<', "url_prefix": "https://h/", "version": "1"},
                    lambda _: f'href="b.iso" {written}<',
                    compute=lambda *_: HASH_A,
                )

    def test_newest_by_picks_the_latest_upload_when_names_do_not_sort(self):
        listing = (
            '{"name":"t_Nov25.iso","mtime":"1763000000","sha1":"' + "a" * 40 + '"},'
            '{"name":"t_Dec25.iso","mtime":"1765000000","sha1":"' + "b" * 40 + '"},'
            '{"name":"t_Oct25.iso","mtime":"1760000000","sha1":"' + "c" * 40 + '"}'
        )
        image = self.resolve(
            {"page": "https://a/m", "pattern": r'"name":"(?P<file>t_(?P<version>[A-Z][a-z]{2}\d{2})\.iso)","mtime":"(?P<mtime>\d+)","sha1":"(?P<sha1>[0-9a-f]{40})"',
             "url_template": "https://a/d/{file}", "newest": True, "newest_by": ["mtime"]},
            lambda _: listing,
            compute=lambda *_: HASH_A,
        )
        self.assertEqual((image["url"], image["version"]), ("https://a/d/t_Dec25.iso", "Dec25"))

    def test_a_published_hash_that_is_not_sha256_is_refused(self):
        with self.assertRaises(network.SourceError):
            self.resolve(
                {"page": "https://h/j", "pattern": r'"url":"(?P<url>[^"]*a-(?P<version>\d+)\.iso)","sha_sum":"(?P<sha256>\w+)"'},
                lambda _: '{"url":"https://h/a-7.iso","sha_sum":"abc"}',
            )

    def test_a_check_file_naming_no_algorithm_is_refused(self):
        with self.assertRaises(network.SourceError):
            self.resolve(
                {"page": "https://h/p", "pattern": r"(?P<url>//h/a-(?P<version>\d+)\.iso)", "verify_suffix": ".sum"},
                lambda _: "//h/a-7.iso",
            )

    def test_hash_file_next_to_the_image(self):
        pages = {"https://h/p": "//h/a-7.iso", "https://h/a-7.iso.sha256": f"{HASH_B}  a-7.iso"}
        image = self.resolve(
            {"page": "https://h/p", "pattern": r"(?P<url>//h/a-(?P<version>\d+)\.iso)", "hash_suffix": ".sha256"},
            pages.__getitem__,
        )
        self.assertEqual((image["url"], image["sha256"]), ("https://h/a-7.iso", HASH_B))

    def test_a_listed_sha512_is_checked_during_the_computation(self):
        expected = "c" * 128
        seen = []
        pages = {"https://h/p": "https://h/a.iso", "https://h/a.iso.sha512": expected}

        def compute(*args):
            seen.append(args)
            return HASH_A

        extra = {"page": "https://h/p", "pattern": r"https://h/a\.iso", "verify_suffix": ".sha512", "version": "1"}
        self.resolve(extra, pages.__getitem__, compute=compute)
        self.assertEqual(seen, [("https://h/a.iso", "sha512", expected)])

    def test_hash_file_named_without_the_image_extension(self):
        pages = {"https://h/p": "https://h/iso/a-7.iso", "https://h/sums/a-7.sha256.txt": f"{HASH_B}  a-7.iso"}
        extra = {
            "page": "https://h/p", "pattern": r"https://h/iso/a-(?P<version>\d+)\.iso",
            "hash_replace": [r"/iso/(.+)\.iso$", r"/sums/\1"], "hash_suffix": ".sha256.txt",
        }
        image = self.resolve(extra, pages.__getitem__)
        self.assertEqual((image["url"], image["sha256"]), ("https://h/iso/a-7.iso", HASH_B))

    def test_a_listed_sha512_with_another_name_is_checked(self):
        expected = "c" * 128
        seen = []
        pages = {"https://h/p": "https://h/a.iso", "https://h/a-sha512.checksum": expected}
        extra = {
            "page": "https://h/p", "pattern": r"https://h/a\.iso", "version": "1",
            "hash_replace": [r"\.iso$", ""], "verify_suffix": "-sha512.checksum",
        }
        self.resolve(extra, pages.__getitem__, compute=lambda *args: seen.append(args) or HASH_A)
        self.assertEqual(seen, [("https://h/a.iso", "sha512", expected)])

    def test_the_line_naming_the_image_is_read_in_a_shared_list(self):
        listed = "\n".join((
            f"SHA512 (a.iso.torrent) = {'a' * 128}",
            f"SHA512 (b.iso) = {'b' * 128}",
            f"SHA512 (a.iso) = {'c' * 128}",
        ))
        seen = []
        pages = {"https://h/p": "https://h/d/a.iso", "https://h/d/SHA512": listed}
        extra = {
            "page": "https://h/p", "pattern": r"https://h/d/a\.iso", "version": "1",
            "hash_replace": [r"[^/]+$", ""], "verify_suffix": "SHA512",
        }
        self.resolve(extra, pages.__getitem__, compute=lambda *args: seen.append(args) or HASH_A)
        self.assertEqual(seen, [("https://h/d/a.iso", "sha512", "c" * 128)])

    def test_a_list_that_does_not_name_the_image_is_refused(self):
        pages = {"https://h/p": "https://h/a-7.iso", "https://h/a-7.iso.sha256": f"{HASH_A}  b.iso\n{HASH_B}  c.iso"}
        with self.assertRaises(network.SourceError):
            self.resolve({"page": "https://h/p", "pattern": r"https://h/a-(?P<version>\d+)\.iso", "hash_suffix": ".sha256"}, pages.__getitem__)

    def test_a_file_without_the_image_name_is_read_only_when_it_is_a_bare_hash(self):
        address = {"page": "https://h/p", "pattern": r"https://h/a-(?P<version>\d+)\.iso", "hash_suffix": ".sums"}
        pages = {"https://h/p": "https://h/a-7.iso"}
        bare = self.resolve(address, (pages | {"https://h/a-7.iso.sums": f"{HASH_A}\n"}).__getitem__)
        self.assertEqual(bare["sha256"], HASH_A)
        for text in (f"{HASH_A}  other file.iso", f"b-7.iso: {HASH_A}"):
            with self.subTest(text), self.assertRaises(network.SourceError):
                self.resolve(address, (pages | {"https://h/a-7.iso.sums": text}).__getitem__)

    def test_a_hash_published_for_another_file_is_refused(self):
        pages = {"https://h/p": "https://h/a-7.iso", "https://h/a-7.iso.sums": f"# sha256sum:\n{HASH_A}  b-7.iso\n"}
        address = {"page": "https://h/p", "pattern": r"https://h/a-(?P<version>\d+)\.iso"}
        for extra in ({"hash_suffix": ".sums"}, {"hash_template": "https://h/a-{version}.iso.sums"}):
            with self.subTest(extra), self.assertRaisesRegex(network.SourceError, r"does not name a-7\.iso: .*b-7\.iso"):
                self.resolve(address | extra, pages.__getitem__)

    def test_a_bare_hash_is_the_one_of_the_image_it_sits_next_to(self):
        pages = {"https://h/p": "https://h/a-7.iso", "https://h/a-7.iso.sums": f"{HASH_A}\n"}
        extra = {"page": "https://h/p", "pattern": r"https://h/a-(?P<version>\d+)\.iso", "hash_suffix": ".sums"}
        self.assertEqual(self.resolve(extra, pages.__getitem__)["sha256"], HASH_A)

    def test_a_sha256_listed_under_another_name_is_checked_during_the_computation(self):
        seen = []
        pages = {"https://h/p": "https://h/a.iso", "https://h/a.iso.sha256": f"{HASH_B}  b.iso"}
        extra = {"page": "https://h/p", "pattern": r"https://h/a\.iso", "verify_suffix": ".sha256", "version": "1"}
        self.resolve(extra, pages.__getitem__, compute=lambda *args: seen.append(args) or HASH_B)
        self.assertEqual(seen, [("https://h/a.iso", "sha256", HASH_B)])

    def test_a_listed_md5_is_checked_during_the_computation(self):
        seen = []
        pages = {"https://h/p": "https://h/d/a.img", "https://h/d/md5.txt": f"MD5 (a.img) = {'d' * 32}"}
        extra = {
            "page": "https://h/p", "pattern": r"https://h/d/a\.img", "version": "1",
            "hash_replace": [r"[^/]+$", ""], "verify_suffix": "md5.txt",
        }
        self.resolve(extra, pages.__getitem__, compute=lambda *args: seen.append(args) or HASH_A)
        self.assertEqual(seen, [("https://h/d/a.img", "md5", "d" * 32)])

    def test_a_kept_hash_is_reused_only_while_address_and_size_hold(self):
        extra = {"page": "https://h/p", "pattern": r"https://h/a\.iso", "version": "1"}
        fetch = lambda _: "https://h/a.iso"
        kept = self.resolve(
            extra, fetch, previous={"url": "https://h/a.iso", "size_bytes": 5, "sha256": HASH_B},
            compute=lambda *_: self.fail("must not download again"),
        )
        changed = self.resolve(
            extra, fetch, previous={"url": "https://h/a.iso", "size_bytes": 4, "sha256": HASH_B},
            compute=lambda *_: HASH_A,
        )
        self.assertEqual((kept["sha256"], changed["sha256"]), (HASH_B, HASH_A))

    def test_the_latest_redirect_names_the_file(self):
        answer = mock.MagicMock()
        answer.__enter__.return_value = answer
        answer.geturl.return_value = "https://h/d/a-7.img.xz"
        extra = {"latest": "https://h/latest", "pattern": r"https://h/d/a-(?P<version>\d+)\.img\.xz", "hash_suffix": ".sha256"}
        with mock.patch.object(sources, "request", return_value=answer):
            image = self.resolve(extra, lambda _: f"{HASH_A}  a-7.img.xz")
            self.assertEqual((image["url"], image["version"], image["sha256"]), ("https://h/d/a-7.img.xz", "7", HASH_A))
            with self.assertRaisesRegex(network.SourceError, "no address matches"):
                self.resolve({**extra, "pattern": r"other"}, lambda _: "")

    def test_prefix_size_and_fixed_version_from_the_source(self):
        extra = {
            "page": "https://h/j", "url_prefix": "https://h/d/", "version": "stable",
            "pattern": r'"(?P<url>a\.img)","size":(?P<size>\d+),"sha":"(?P<sha256>\w+)"',
        }
        image = self.resolve(extra, lambda _: f'"a.img","size":9,"sha":"{HASH_A}"')
        self.assertEqual((image["url"], image["size_bytes"], image["version"]), ("https://h/d/a.img", 9, "stable"))

    def test_plain_http_is_refused(self):
        with self.assertRaises(network.SourceError):
            self.resolve({"page": "https://h/p", "pattern": r"http://h/a\.iso", "hash_suffix": ".s"}, lambda _: "http://h/a.iso")


if __name__ == "__main__":
    unittest.main()
